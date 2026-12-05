"""Orchestrator-level admission policies and the observation model (protocol sections 8-9).

A policy sees only an `Observation`. What the observation contains depends on the information mode:

  white      client stats + server telemetry (KV usage, running/waiting, preemptions) + workflow knowledge
  black      client stats only (per-request timings, token counts, errors, in-flight counts)
  app        client stats + workflow knowledge (topology, expected per-stage tokens from a history profile)

Server telemetry is fetched by `ServerView`, which exists only in white mode. In black/app modes the observation
has `server=None`, and a policy that declares `needs = {"server"}` cannot be constructed (LeakError). The request
client in those modes is wrapped by `GuardedClient`, which raises on any telemetry call.

Policies decide admission of whole workflows (MARS-style root admission). Once admitted, a workflow's dependent
stages run without further gating. Every decision call is timed (scheduler overhead).
"""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, field

from e1.telemetry import parse

STAGES = ("planner", "executor", "verifier")


class LeakError(RuntimeError):
    pass


@dataclass
class WfInfo:
    wid: str
    cls: str  # workload class ("long", "short", ...)
    arrival: float
    est_prompt_tokens: list[int]  # application estimate per stage (app/white); [] when unknown (black)
    out_tokens: int
    admitted: float | None = None
    stage: int = -1  # index of the running/last started stage
    done: bool = False


@dataclass
class ClientStats:
    """Everything an application sees from responses alone."""

    inflight_wf: int = 0
    inflight_req: int = 0
    completed_req: int = 0
    errors: int = 0
    ttft_ewma_ms: float | None = None
    ttft_recent: deque = field(default_factory=lambda: deque(maxlen=64))
    tok_per_char: float | None = None  # learned from usage.prompt_tokens / prompt chars
    learned: dict = field(default_factory=dict)  # class -> recent max (prompt + output) tokens of one request
    _recent: dict = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def on_request_end(self, ttft_ms: float | None, prompt_tokens: int | None, prompt_chars: int, ok: bool,
                       cls: str = "default", out_tokens: int = 0) -> None:
        with self.lock:
            if prompt_tokens:
                q = self._recent.setdefault(cls, deque(maxlen=32))
                q.append(prompt_tokens + out_tokens)
                self.learned[cls] = max(q)
            self.inflight_req -= 1
            self.completed_req += 1
            if not ok:
                self.errors += 1
            if ttft_ms is not None:
                self.ttft_recent.append(ttft_ms)
                self.ttft_ewma_ms = ttft_ms if self.ttft_ewma_ms is None else 0.8 * self.ttft_ewma_ms + 0.2 * ttft_ms
            if prompt_tokens and prompt_chars:
                r = prompt_tokens / prompt_chars
                self.tok_per_char = r if self.tok_per_char is None else 0.9 * self.tok_per_char + 0.1 * r


class ServerView:
    """White mode only: cached /metrics gauges, refreshed at most every `period_s`."""

    def __init__(self, metrics_client, period_s: float = 0.25):
        self.c, self.period, self._t, self._v, self.misses = metrics_client, period_s, 0.0, {}, 0
        self.lock = threading.Lock()

    def get(self) -> dict:
        with self.lock:
            if time.time() - self._t >= self.period:
                try:
                    m = parse(self.c.metrics_text())
                    self._v = {"kv": m.get("vllm:kv_cache_usage_perc"), "running": m.get("vllm:num_requests_running"),
                               "waiting": m.get("vllm:num_requests_waiting"),
                               "preemptions": m.get("vllm:num_preemptions_total")}
                except Exception:  # noqa: BLE001 - keep the stale view rather than crash; count the miss
                    self.misses += 1
                self._t = time.time()
            return dict(self._v)


@dataclass
class Observation:
    mode: str
    now: float
    client: ClientStats
    running: list[WfInfo]
    server: dict | None = None  # white only
    app: dict | None = None  # white and app only: {"stages": 3, "profile": {...}}


class Policy:
    name = "base"
    needs: frozenset = frozenset()

    def __init__(self, mode: str, **params):
        if "server" in self.needs and mode != "white":
            raise LeakError(f"{self.name} needs server telemetry, unavailable in {mode} mode")
        if "app" in self.needs and mode == "black":
            raise LeakError(f"{self.name} needs application knowledge, unavailable in black mode")
        self.mode, self.params = mode, params

    def decide(self, pending: list[WfInfo], obs: Observation) -> tuple[list[WfInfo], list[WfInfo]]:
        """Return (admit, reject). Called under the dispatcher lock whenever state changes, and every 50 ms."""
        raise NotImplementedError

    def on_request_end(self, wf: WfInfo, stage: int, ttft_ms: float | None, obs: Observation) -> None:
        pass


def _fifo_until(pending, ok):
    out = []
    for w in pending:
        if not ok(out, w):
            break
        out.append(w)
    return out


class Native(Policy):
    """Baseline 1: admit everything immediately (vLLM's own scheduler handles contention)."""

    name = "native"

    def decide(self, pending, obs):
        return list(pending), []


class FixedLimit(Policy):
    """Baseline 2: at most L workflows in flight."""

    name = "fixed"

    def decide(self, pending, obs):
        room = self.params["limit"] - len(obs.running)
        return pending[: max(0, room)], []


def est_tokens(w: WfInfo, obs: Observation) -> int:
    """Footprint estimate of one workflow's largest stage (prompt + output). Uses application estimates when present,
    else the recent per-class maximum observed in responses (black)."""
    if w.est_prompt_tokens:
        return max(w.est_prompt_tokens) + w.out_tokens
    return int(obs.client.learned.get(w.cls) or 4000)  # black: learned from responses; prior 4,000 until then


class TokenBudget(Policy):
    """Baseline 3: admit while the sum of in-flight footprint estimates stays <= budget tokens."""

    name = "token_budget"

    def decide(self, pending, obs):
        used = sum(est_tokens(w, obs) for w in obs.running)
        cap = self.params["budget"]

        def ok(acc, w):
            return used + sum(est_tokens(x, obs) for x in acc) + est_tokens(w, obs) <= cap or (not obs.running and not acc)

        return _fifo_until(pending, ok), []


class KVThreshold(Policy):
    """Baseline 4 (white only): admit one workflow per decision while measured KV usage < theta."""

    name = "kv_threshold"
    needs = frozenset({"server"})

    def decide(self, pending, obs):
        kv = (obs.server or {}).get("kv")
        if pending and (kv is None or kv < self.params["theta"]):
            return pending[:1], []
        return [], []


class AdaptiveAIMD(Policy):
    """Baseline 5 (black signal): in-flight limit with additive increase / multiplicative decrease on TTFT.
    If a completed request's TTFT exceeds `ttft_target_ms`, limit *= beta (once per `cooldown_s`); otherwise
    limit += alpha / limit."""

    name = "aimd"

    def __init__(self, mode, **p):
        super().__init__(mode, **p)
        self.limit = float(p.get("start", 8))
        self._last_cut = 0.0

    def on_request_end(self, wf, stage, ttft_ms, obs):
        if ttft_ms is None:
            return
        if ttft_ms > self.params["ttft_target_ms"]:
            if obs.now - self._last_cut > self.params.get("cooldown_s", 2.0):
                self.limit = max(self.params.get("min", 1), self.limit * self.params.get("beta", 0.7))
                self._last_cut = obs.now
        else:
            self.limit = min(self.params.get("max", 64), self.limit + self.params.get("alpha", 1.0) / self.limit)

    def decide(self, pending, obs):
        room = int(self.limit) - len(obs.running)
        return pending[: max(0, room)], []


class WorkflowAware(Policy):
    """Policy 6, designed at G-E1.5A from validated findings (E15-D21):

    * H1 (B02, supported): the cliff begins when the summed resident footprint of in-flight workflows exceeds the KV
      pool; a workflow's footprint is its final (verifier) prompt + output, because each child prompt extends its
      parent's cached prefix. So admission is a footprint budget against a known pool: `pool_tokens` comes from
      history (earlier runs), never from the current server, so the policy runs in app mode.
    * H2 (B03, rejected): dependency delay by itself does not evict parents, so no delay term is used.
    * Class awareness (B04): short workflows are admitted ahead of long ones and may backfill around a long head that
      does not fit; a workflow waiting longer than `age_s` is served first and blocks backfill (no starvation).
    * White mode only: if measured KV usage >= `kv_hi`, nothing is admitted (safety against estimate error).

    Params: pool_tokens, eta (target fill, <= 1), age_s, kv_hi (white, optional); ablations (B06):
    class_priority (default True; False = arrival order, with backfill), age_s=None disables aging."""

    name = "workflow_aware"
    needs = frozenset({"app"})

    def decide(self, pending, obs):
        cap = self.params["eta"] * self.params["pool_tokens"]
        used = sum(est_tokens(w, obs) for w in obs.running)
        kv_hi = self.params.get("kv_hi")
        if kv_hi is not None and obs.server and (obs.server.get("kv") or 0) >= kv_hi and obs.running:
            return [], []
        age = self.params.get("age_s", 30.0)
        aged = [] if age is None else [w for w in pending if obs.now - w.arrival >= age]
        rest = [w for w in pending if w not in aged]
        if self.params.get("class_priority", True):
            rest = [w for w in rest if w.cls == "short"] + [w for w in rest if w.cls != "short"]
        order = aged + rest
        admit = []
        for w in order:
            f = est_tokens(w, obs)
            if used + f <= cap or (not obs.running and not admit):
                admit.append(w)
                used += f
            elif w in aged:
                break  # reserve room for the aged head: no backfill past it
        return admit, []


POLICIES = {p.name: p for p in (Native, FixedLimit, TokenBudget, KVThreshold, AdaptiveAIMD, WorkflowAware)}


def make_policy(name: str, mode: str, params: dict) -> Policy:
    if name not in POLICIES:
        raise KeyError(f"unknown policy {name}")
    return POLICIES[name](mode, **params)
