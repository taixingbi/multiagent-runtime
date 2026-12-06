"""E1.5s admission controllers and information model (docs/e1_5s/controller_design.md).

Information modes (what a controller may observe):

  black    client-observable only: per-request timings (TTFT, ITL), token counts in responses, errors, in-flight
           counts, class tags. No workflow structure, no declared sizes, no engine telemetry.
  app      black + application knowledge known before submission: stage count, the workflow's own prompt size
           (characters), declared per-stage output caps, independence, shared-document ids.
  engine   black + validated engine telemetry (/metrics): KV usage, preemptions, prefix-cache hit counters.
  white    app + engine.

Engine telemetry exists only in the `ServerView` handed to engine/white controllers; application knowledge only in
`WfInfo.app` (None in black/engine). Nothing a controller sees carries the phase id, transition times or a hidden
realized output length (trace-only fields). Leakage is enforced at construction (`needs`) and by tests.

P1 controllers: native, fixed (concurrency), aimd (E1.5, TTFT), token_budget (fixed budget on the application
estimate; also the per-workload oracle O1). Adaptive controllers (C3-C5) are added before P2.
"""

from __future__ import annotations

import threading
from collections import deque
from dataclasses import dataclass, field

from e15.policies import ServerView  # noqa: F401  (re-exported for engine/white modes)

MODES = ("black", "app", "engine", "white")
TOK_PER_CHAR_PRIOR = 0.182  # E1.5 ledger: 3,336 tokens / 18,355 chars (planner, 2,400 words)
TAU_PRIOR = 120  # verifier template overhead beyond planner prompt + upstream outputs (E1.5: ~115)


class LeakError(RuntimeError):
    pass


def has_app(mode: str) -> bool:
    return mode in ("app", "white")


def has_engine(mode: str) -> bool:
    return mode in ("engine", "white")


@dataclass
class AppInfo:
    """What the application knows about one workflow before submitting it."""

    stages: int
    out_caps: list[int]  # declared max_tokens per stage (never the hidden realized length)
    prompt_chars: list[int]  # planner prompt chars (chain) or each stage's prompt chars (independent)
    independent: bool
    shared_doc_ids: tuple = ()
    shared_chars: int = 0  # characters of the shared documents (counted once across in-flight sharers)


@dataclass
class WfInfo:
    wid: str
    cls: str
    arrival: float
    app: AppInfo | None  # None in black/engine modes
    admitted: float | None = None
    stage: int = -1
    done: bool = False


@dataclass
class ClientStats:
    """Everything an application sees from responses alone."""

    inflight_wf: int = 0
    inflight_req: int = 0
    completed_req: int = 0
    errors: int = 0
    ttft_ewma_ms: float | None = None
    tok_per_char: float | None = None
    tau: float | None = None  # learned verifier overhead (chain workflows, app/white only uses it)
    learned: dict = field(default_factory=dict)  # class -> recent max (prompt + output) tokens of one request
    recent: deque = field(default_factory=lambda: deque(maxlen=512))  # (t_end, ttft_ms, itl_p50_ms, ok)
    _hist: dict = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def on_request_end(self, t_end: float, ttft_ms: float | None, itl_p50_ms: float | None, prompt_tokens: int | None,
                       prompt_chars: int, ok: bool, cls: str, out_tokens: int) -> None:
        with self.lock:
            if prompt_tokens:
                q = self._hist.setdefault(cls, deque(maxlen=32))
                q.append(prompt_tokens + out_tokens)
                self.learned[cls] = max(q)
            self.inflight_req -= 1
            self.completed_req += 1
            self.errors += not ok
            self.recent.append((t_end, ttft_ms, itl_p50_ms, ok))
            if ttft_ms is not None:
                self.ttft_ewma_ms = ttft_ms if self.ttft_ewma_ms is None else 0.8 * self.ttft_ewma_ms + 0.2 * ttft_ms
            if prompt_tokens and prompt_chars:
                r = prompt_tokens / prompt_chars
                self.tok_per_char = r if self.tok_per_char is None else 0.9 * self.tok_per_char + 0.1 * r

    def on_chain_verifier(self, planner_tokens: int, upstream_out: int, verifier_tokens: int) -> None:
        with self.lock:
            t = verifier_tokens - planner_tokens - upstream_out
            self.tau = t if self.tau is None else 0.9 * self.tau + 0.1 * t


@dataclass
class Observation:
    mode: str
    now: float
    client: ClientStats
    running: list[WfInfo]
    server: dict | None = None  # engine/white only


def f_black(w: WfInfo, obs: Observation) -> int:
    """E1.5 black estimator: recent per-class max request size observed in responses; prior 4,000."""
    return int(obs.client.learned.get(w.cls) or 4000)


def f_app(w: WfInfo, obs: Observation) -> int:
    """Declared peak footprint (controller_design.md 2): chain = P1 + sum(earlier caps) + tau + last cap;
    independent = max over stages of (own prompt + cap). Shared documents are handled by `incremental_cost`."""
    a = w.app
    tpc = obs.client.tok_per_char or TOK_PER_CHAR_PRIOR
    if a.independent:
        return max(round(c * tpc) + m for c, m in zip(a.prompt_chars, a.out_caps, strict=True))
    tau = obs.client.tau if obs.client.tau is not None else TAU_PRIOR
    return round(a.prompt_chars[0] * tpc) + sum(a.out_caps[:-1]) + round(tau) + a.out_caps[-1]


def incremental_cost(w: WfInfo, obs: Observation, held: list[WfInfo]) -> int:
    """App footprint of admitting `w` next to `held`: shared documents already held count once."""
    f = f_app(w, obs)
    a = w.app
    if a.shared_doc_ids and any(x.app and x.app.shared_doc_ids == a.shared_doc_ids for x in held):
        f -= round(a.shared_chars * (obs.client.tok_per_char or TOK_PER_CHAR_PRIOR))
    return max(f, 1)


def used_tokens(obs: Observation, extra: list[WfInfo] = ()) -> int:
    held, tot = [], 0
    for w in [*obs.running, *extra]:
        tot += incremental_cost(w, obs, held)
        held.append(w)
    return tot


class Policy:
    name = "base"
    needs: frozenset = frozenset()  # subset of {"app", "engine"}

    def __init__(self, mode: str, **params):
        if mode not in MODES:
            raise ValueError(f"unknown mode {mode}")
        if "app" in self.needs and not has_app(mode):
            raise LeakError(f"{self.name} needs application knowledge, unavailable in {mode} mode")
        if "engine" in self.needs and not has_engine(mode):
            raise LeakError(f"{self.name} needs engine telemetry, unavailable in {mode} mode")
        self.mode, self.params = mode, params

    def decide(self, pending: list[WfInfo], obs: Observation) -> tuple[list[WfInfo], list[WfInfo]]:
        raise NotImplementedError

    def on_request_end(self, wf: WfInfo, stage: int, ttft_ms: float | None, obs: Observation) -> None:
        pass

    def state(self, obs: Observation) -> dict:
        return {}


class Native(Policy):
    """C0: admit everything immediately."""

    name = "native"

    def decide(self, pending, obs):
        return list(pending), []


class FixedLimit(Policy):
    """C1: at most `limit` workflows in flight."""

    name = "fixed"

    def decide(self, pending, obs):
        return pending[: max(0, self.params["limit"] - len(obs.running))], []

    def state(self, obs):
        return {"limit": self.params["limit"]}


class AdaptiveAIMD(Policy):
    """C1b: E1.5's AIMD on TTFT (src/e15/policies.py AdaptiveAIMD), unchanged logic."""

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
        return pending[: max(0, int(self.limit) - len(obs.running))], []

    def state(self, obs):
        return {"limit": round(self.limit, 3)}


class TokenBudget(Policy):
    """C2 / O1: FIFO admission while the application footprint of in-flight workflows stays <= `budget` tokens
    (E1.5 accounting, declared estimator, shared documents counted once). Admits one when idle."""

    name = "token_budget"
    needs = frozenset({"app"})

    def decide(self, pending, obs):
        cap, admit = self.params["budget"], []
        used = used_tokens(obs)
        for w in pending:
            f = incremental_cost(w, obs, [*obs.running, *admit])
            if used + f <= cap or (not obs.running and not admit):
                admit.append(w)
                used += f
            else:
                break
        return admit, []

    def state(self, obs):
        return {"budget": self.params["budget"], "used": used_tokens(obs)}


POLICIES = {p.name: p for p in (Native, FixedLimit, AdaptiveAIMD, TokenBudget)}


def make_policy(name: str, mode: str, params: dict) -> Policy:
    if name not in POLICIES:
        raise KeyError(f"unknown policy {name}")
    return POLICIES[name](mode, **params)
