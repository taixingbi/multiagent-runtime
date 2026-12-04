"""Offline model of vLLM V1 automatic prefix caching (APC), used for B08 replay and the mock backend.

Mirrors the documented design (vLLM docs, design/prefix_caching):
  * only FULL blocks of `block_size` tokens are cached;
  * block hash = hash(parent_hash, block_tokens, extra) -> a chain, so a block hits only if its whole
    prefix hits;
  * freed blocks join an LRU free queue in REVERSE order (a request's tail block is evicted first);
  * blocks referenced by running requests cannot be evicted.
Simplifications (labelled indirect in reports): no chunked-prefill interleaving, no preemption model,
and generated tokens are cached as their own token ids (no retokenisation).

Policies: "lru" (vLLM-like) and "opt" (Belady: evict the cached block whose next use is furthest in the
future; requires the full trace, offline only).
"""

from __future__ import annotations

import hashlib
from collections import OrderedDict
from dataclasses import dataclass, field


def block_hashes(tokens: list[int], block_size: int = 16, extra: str = "") -> list[str]:
    out, parent = [], extra
    for i in range(len(tokens) // block_size):
        blk = tokens[i * block_size : (i + 1) * block_size]
        h = hashlib.sha256((parent + "|" + ",".join(map(str, blk))).encode()).hexdigest()[:20]
        out.append(h)
        parent = h
    return out


@dataclass
class SimRequest:
    rid: str
    t_start: float
    t_end: float
    prompt: list[int]
    output: list[int] = field(default_factory=list)


@dataclass
class SimResult:
    rid: str
    prompt_tokens: int
    cached_tokens: int
    evictions_before: int


class BlockCache:
    """Capacity in blocks. `free` holds cached, unreferenced blocks in eviction order (head = next)."""

    def __init__(self, capacity_blocks: int, block_size: int = 16, policy: str = "lru"):
        self.cap, self.bs, self.policy = capacity_blocks, block_size, policy
        self.cached: set[str] = set()
        self.ref: dict[str, int] = {}
        self.free: OrderedDict[str, None] = OrderedDict()
        self.evictions = 0
        self.overflow = 0
        self.next_use: dict[str, list[float]] = {}

    def lookup(self, hashes: list[str]) -> int:
        n = 0
        for h in hashes:
            if h not in self.cached:
                break
            n += 1
        return n

    def _used(self) -> int:
        return len(self.cached)

    def _evict_one(self, now: float) -> bool:
        if not self.free:
            return False
        if self.policy == "opt":
            def nu(h: str) -> float:
                for t in self.next_use.get(h, []):
                    if t > now:
                        return t
                return float("inf")
            victim = max(self.free, key=nu)
        else:
            victim = next(iter(self.free))
        del self.free[victim]
        self.cached.discard(victim)
        self.evictions += 1
        return True

    def acquire(self, hashes: list[str], uncached_partial: int, now: float) -> None:
        """Reference all blocks of a running request; allocate missing ones (evicting if needed)."""
        for h in hashes:  # touch hits first so they cannot be chosen as victims below
            if h in self.free:
                del self.free[h]
            if h in self.cached:
                self.ref[h] = self.ref.get(h, 0) + 1
        for h in hashes:
            if h in self.cached and h in self.ref:
                continue
            if h not in self.cached:
                while self._used() + 1 > self.cap:
                    if not self._evict_one(now):
                        self.overflow += 1  # vLLM would preempt/queue here; counted, not modelled
                        break
                self.cached.add(h)
            self.ref[h] = self.ref.get(h, 0) + 1

    def release(self, hashes: list[str]) -> None:
        for h in reversed(hashes):  # tail first into the queue -> tail evicted first
            self.ref[h] -= 1
            if self.ref[h] == 0:
                del self.ref[h]
                if h in self.cached:
                    self.free[h] = None


def replay(reqs: list[SimRequest], capacity_blocks: int, block_size: int = 16, policy: str = "lru",
           extra: str = "") -> list[SimResult]:
    """Event-driven replay: admissions at t_start, releases at t_end (releases before admissions at ties)."""
    cache = BlockCache(capacity_blocks, block_size, policy)
    hp = {r.rid: block_hashes(r.prompt, block_size, extra) for r in reqs}
    hall = {r.rid: block_hashes(r.prompt + r.output, block_size, extra) for r in reqs}
    if policy == "opt":
        for r in sorted(reqs, key=lambda x: x.t_start):
            for h in hp[r.rid]:
                cache.next_use.setdefault(h, []).append(r.t_start)
    ev = [(r.t_end, 0, r.rid) for r in reqs] + [(r.t_start, 1, r.rid) for r in reqs]
    ev.sort()
    byid = {r.rid: r for r in reqs}
    res = {}
    for t, kind, rid in ev:
        if kind == 0:
            cache.release(hall[rid])
            continue
        r = byid[rid]
        n = cache.lookup(hp[rid])
        # a fully cached prompt still recomputes its last token in vLLM; report at block granularity
        if n * block_size >= len(r.prompt) and n > 0:
            n -= 1
        res[rid] = SimResult(rid, len(r.prompt), n * block_size, cache.evictions)
        cache.acquire(hall[rid], 0, t)
    return [res[r.rid] for r in reqs]


def hit_rate(results: list[SimResult]) -> float:
    p = sum(r.prompt_tokens for r in results)
    return sum(r.cached_tokens for r in results) / p if p else 0.0
