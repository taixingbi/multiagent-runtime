"""E1.5 workflow drivers: sustained closed loop (B01-B04) and open loop with orchestrator admission (B05-B06).

Workflows are E1's sequential Planner -> Executor -> Verifier (same prompts via e1.prompts.build_messages, same
fixed-output and sampling settings). WL-I issues three *independent* requests per workflow instead: same roles,
same sizes and timing, but each stage gets its own unique document and unique filler in place of upstream outputs,
so no request can reuse another's prefix (matched no-dependency control, protocol section 2).

Latency of a workflow is measured from its arrival (open loop) or from its slot pick-up (closed loop) to the end
of its last request, so admission waiting and scheduler overhead are included.
"""

from __future__ import annotations

import hashlib
import json
import random
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from e1.prompts import build_messages
from e1.tasks import synthetic_document, synthetic_task, synthetic_w5
from e15.policies import STAGES, ClientStats, Native, Observation, Policy, ServerView, WfInfo

MAX_MODEL_LEN = 4096


class TaskFactory:
    """Deterministic synthetic tasks by (index, class). Distinct seeds per run => distinct documents."""

    def __init__(self, workload: str, doc_words: int, seed: int, short_words: int = 300, n_hint: int = 512,
                 shared_fraction: float = 0.5):
        self.wl, self.words, self.seed, self.short = workload, doc_words, seed, short_words
        self._w5 = synthetic_w5(n_hint, doc_words, shared_fraction, seed=seed + 7) if workload == "WL-B" else None

    def words_for(self, cls: str) -> int:
        return self.short if cls == "short" else self.words

    def get(self, idx: int, cls: str) -> list[dict]:
        """One task per workflow, or three (one per stage) for WL-I."""
        base = self.seed * 1_000_000 + idx * 3
        if self.wl == "WL-B":
            return [self._w5[idx]]
        if self.wl == "WL-I":
            return [synthetic_task(self.words_for(cls), base + s) for s in range(3)]
        return [synthetic_task(self.words_for(cls), base)]


def filler(wid: str, k: int) -> str:
    """Unique, deterministic stand-in for an upstream output in WL-I (about the size of a 64-token agent output)."""
    return synthetic_document(46, int(hashlib.md5(f"{wid}/{k}".encode()).hexdigest()[:8], 16))


@dataclass
class RunCfg:
    client: object
    out_dir: Path
    name: str
    workload: str
    layout: str = "P2"
    out_tokens: int = 64
    gap_s: float = 0.0
    seed: int = 0
    mode: str = "white"  # information mode of the scheduler (white | black | app)
    profile: dict = field(default_factory=dict)  # app knowledge: class -> expected prompt tokens per stage
    stats: ClientStats = field(default_factory=ClientStats)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def __post_init__(self):
        self.out_dir.mkdir(parents=True, exist_ok=True)

    def write(self, fname: str, row: dict) -> None:
        with self._lock, (self.out_dir / fname).open("a") as f:
            f.write(json.dumps(row, sort_keys=True) + "\n")


def run_workflow(cfg: RunCfg, wf: WfInfo, tasks: list[dict], slot: int | None, on_req_end=None) -> dict:
    """Execute one workflow's three dependent stages (or WL-I's three independent requests)."""
    outs: dict[str, str] = {}
    parent = None
    t_first_start, status = None, "completed"
    indep = cfg.workload == "WL-I"
    for s, role in enumerate(STAGES):
        if s and cfg.gap_s:
            time.sleep(cfg.gap_s)
        task = tasks[s] if indep else tasks[0]
        upstream = ({"planner": filler(wf.wid, 1)} if s >= 1 else {}) if indep else outs
        if indep and s == 2:
            upstream = {"planner": filler(wf.wid, 2), "executor": filler(wf.wid, 3)}
        msgs = build_messages(cfg.layout, role, task, upstream)
        chars = sum(len(m["content"]) for m in msgs)
        wf.stage = s
        with cfg.stats.lock:
            cfg.stats.inflight_req += 1
        g = cfg.client.chat(msgs, cfg.out_tokens, temperature=0.0, seed=cfg.seed, fixed_output=True)
        t_first_start = t_first_start or g.t_start
        ok = g.status == "ok"
        cfg.stats.on_request_end(g.ttft_ms, g.prompt_tokens, chars, ok, wf.cls, g.completion_tokens or 0)
        rid = uuid.uuid4().hex[:16]
        cfg.write("request_ledger.jsonl", {
            "request_id": rid, "workflow_id": wf.wid, "cls": wf.cls, "slot": slot, "role": role, "order": s,
            "parent_request_id": None if indep else parent, "independent": indep, "workload": cfg.workload,
            "layout": cfg.layout, "input_tokens": g.prompt_tokens, "output_tokens": g.completion_tokens,
            "cached_tokens": g.cached_tokens, "prompt_chars": chars, "t_start": g.t_start, "t_first": g.t_first,
            "t_end": g.t_end, "ttft_ms": g.ttft_ms, "e2e_ms": g.e2e_ms, "status": g.status, "error": g.error,
            "finish_reason": g.finish_reason, "gap_s": cfg.gap_s, "max_tokens": cfg.out_tokens, **g.itl()})
        cfg.write("request_manifest.jsonl", {"request_id": rid, "workflow_id": wf.wid, "role": role,
                                             "messages": msgs, "output_text": g.text})
        if on_req_end:
            on_req_end(wf, s, g.ttft_ms)
        if not ok:
            status = "error"
            break
        outs[role] = g.text
        parent = rid
    wf.done = True
    t_end = time.time()
    row = {"workflow_id": wf.wid, "cls": wf.cls, "slot": slot, "arrival": wf.arrival, "admitted": wf.admitted,
           "t_first_start": t_first_start, "t_end": t_end, "status": status, "stages_done": len(outs),
           "latency_s": t_end - wf.arrival, "admit_wait_s": (wf.admitted or wf.arrival) - wf.arrival,
           "task_ids": [t["task_id"] for t in tasks]}
    cfg.write("workflows.jsonl", row)
    return row


def est_prompts(cfg: RunCfg, cls: str) -> list[int]:
    """Application knowledge (app/white modes only): expected prompt tokens per stage from a history profile."""
    if cfg.mode == "black":
        return []
    return list(cfg.profile.get(cls, []))


def closed_loop(cfg: RunCfg, factory: TaskFactory, concurrency: int, n_workflows: int, stagger_s: float = 2.0,
                short_slots: int = 0) -> list[dict]:
    """c slots; each starts its next workflow as soon as its previous one ends, until n_workflows have started.
    Slots 0..short_slots-1 run the short class (WL-M); slot starts are spread over stagger_s (0 = one wave)."""
    nxt = iter(range(n_workflows))
    lock = threading.Lock()
    rows: list[dict] = []

    def slot(j: int) -> None:
        if stagger_s:
            time.sleep(stagger_s * j / max(1, concurrency))
        cls = "short" if j < short_slots else "long"
        while True:
            with lock:
                i = next(nxt, None)
            if i is None:
                return
            now = time.time()
            wf = WfInfo(f"{cfg.seed}-{i:05d}", cls, now, est_prompts(cfg, cls), cfg.out_tokens, admitted=now)
            r = run_workflow(cfg, wf, factory.get(i, cls), j)
            with lock:
                rows.append(r)

    with ThreadPoolExecutor(concurrency) as ex:
        list(ex.map(slot, range(concurrency)))
    return rows


class Dispatcher:
    """Open-loop admission: arrivals queue here; the policy decides admissions from an Observation."""

    def __init__(self, cfg: RunCfg, policy: Policy, server_view: ServerView | None, max_workers: int = 256):
        if cfg.mode != "white" and server_view is not None:
            raise ValueError("server view must not exist outside white mode")
        self.cfg, self.policy, self.sv = cfg, policy, server_view
        self.pending: list[tuple[WfInfo, list[dict]]] = []
        self.running: list[WfInfo] = []
        self.cond = threading.Condition()
        self.pool = ThreadPoolExecutor(max_workers)
        self.overhead_s, self.decisions, self.stop = 0.0, 0, False
        self.rejected: list[WfInfo] = []
        self._t = threading.Thread(target=self._loop, daemon=True)

    def obs(self) -> Observation:
        server = self.sv.get() if self.sv is not None else None
        app = {"stages": 3, "profile": self.cfg.profile} if self.cfg.mode in ("white", "app") else None
        return Observation(self.cfg.mode, time.time(), self.cfg.stats, list(self.running), server, app)

    def submit(self, wf: WfInfo, tasks: list[dict]) -> None:
        with self.cond:
            self.pending.append((wf, tasks))
            self.cond.notify()

    def _req_end(self, wf, stage, ttft):
        self.policy.on_request_end(wf, stage, ttft, self.obs())
        with self.cond:
            self.cond.notify()

    def _run(self, wf, tasks):
        try:
            run_workflow(self.cfg, wf, tasks, None, self._req_end)
        finally:
            with self.cond:
                self.running.remove(wf)
                self.cfg.stats.inflight_wf -= 1
                self.cond.notify()

    def _loop(self) -> None:
        with self.cond:
            while not self.stop:
                if self.pending:
                    t0 = time.perf_counter()
                    o = self.obs()
                    admit, reject = self.policy.decide([w for w, _ in self.pending], o)
                    self.overhead_s += time.perf_counter() - t0
                    self.decisions += 1
                    ids_a, ids_r = {w.wid for w in admit}, {w.wid for w in reject}
                    if ids_a or ids_r:
                        self.cfg.write("sched_trace.jsonl", {
                            "t": o.now, "admit": sorted(ids_a), "reject": sorted(ids_r), "pending": len(self.pending),
                            "running": len(self.running), "server": o.server, "ttft_ewma_ms": o.client.ttft_ewma_ms,
                            "policy_state": getattr(self.policy, "limit", None)})
                    keep = []
                    for w, t in self.pending:
                        if w.wid in ids_a:
                            w.admitted = time.time()
                            self.running.append(w)
                            self.cfg.stats.inflight_wf += 1
                            self.pool.submit(self._run, w, t)
                        elif w.wid in ids_r:
                            self.rejected.append(w)
                            self.cfg.write("workflows.jsonl", {"workflow_id": w.wid, "cls": w.cls, "arrival": w.arrival,
                                                               "status": "rejected", "t_end": time.time()})
                        else:
                            keep.append((w, t))
                    self.pending = keep
                self.cond.wait(0.05)

    def start(self):
        self._t.start()

    def shutdown(self, drain_cap_s: float) -> dict:
        """Stop admitting at the drain cap; never-admitted workflows are 'incomplete_pending'. Workflows still running
        at the cap are allowed to finish (so the next run starts clean) but are marked late in the summary."""
        deadline = time.time() + drain_cap_s
        while time.time() < deadline:
            with self.cond:
                if not self.pending and not self.running:
                    break
            time.sleep(0.2)
        with self.cond:
            self.stop = True
            left = list(self.pending)
            late = [w.wid for w in self.running]
            self.pending = []
            self.cond.notify()
        for w, _ in left:
            self.cfg.write("workflows.jsonl", {"workflow_id": w.wid, "cls": w.cls, "arrival": w.arrival,
                                               "status": "incomplete_pending", "t_end": time.time()})
        self.pool.shutdown(wait=True)
        return {"incomplete_pending": len(left), "running_at_cap": late, "rejected": len(self.rejected),
                "decisions": self.decisions, "overhead_s": self.overhead_s}


def open_loop(cfg: RunCfg, factory: TaskFactory, policy: Policy, rate: float, duration_s: float, drain_cap_s: float,
              short_frac: float = 0.0, server_view: ServerView | None = None) -> dict:
    """Poisson arrivals at `rate` workflows/s for duration_s (seeded: identical trace under every policy)."""
    rng = random.Random(cfg.seed * 7919 + 1)
    times, t = [], 0.0
    while True:
        t += rng.expovariate(rate)
        if t >= duration_s:
            break
        times.append((t, "short" if rng.random() < short_frac else "long"))
    d = Dispatcher(cfg, policy, server_view)
    d.start()
    t0 = time.time()
    for i, (at, cls) in enumerate(times):
        delay = t0 + at - time.time()
        if delay > 0:
            time.sleep(delay)
        now = time.time()
        d.submit(WfInfo(f"{cfg.seed}-{i:05d}", cls, now, est_prompts(cfg, cls), cfg.out_tokens), factory.get(i, cls))
    summ = d.shutdown(drain_cap_s)
    summ |= {"offered": len(times), "offered_period_s": duration_s, "arrival_trace_sha": hashlib.sha256(json.dumps(times).encode()).hexdigest()[:16]}
    return summ


__all__ = ["MAX_MODEL_LEN", "Dispatcher", "Native", "RunCfg", "TaskFactory", "closed_loop", "open_loop",
           "run_workflow"]
