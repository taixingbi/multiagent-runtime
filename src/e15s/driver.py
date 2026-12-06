"""E1.5s drivers: open loop over a deterministic trace (stationary or phased) and isolated sequential runs (c = 1).

Same request body as E1/E1.5 (e15 StreamClient: sampling pins, streaming usage, fixed-output mode). Every workflow
is the 3-stage P2 chain, or WL-I's independent stages (shape NR). Per-workflow realized output lengths come from
the trace; controllers see only the declared caps (`AppInfo.out_caps`, app/white modes).

Latency is measured from arrival, so admission queueing is included. `workflows.jsonl` carries the trace fields
(phase, shape parameters) for analysis; none of them is passed to a controller.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from e1.prompts import build_messages
from e15.driver import filler
from e15s.policies import AppInfo, ClientStats, Observation, Policy, WfInfo, has_app, has_engine
from e15s.workload import N_STAGES, tasks_for

STAGES = ("planner", "executor", "verifier")
LAYOUT = "P2"


@dataclass
class RunCfg:
    client: object
    out_dir: Path
    name: str
    seed: int
    mode: str  # controller information mode (black | app | engine | white)
    stats: ClientStats = field(default_factory=ClientStats)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def __post_init__(self):
        self.out_dir.mkdir(parents=True, exist_ok=True)

    def write(self, fname: str, row: dict) -> None:
        with self._lock, (self.out_dir / fname).open("a") as f:
            f.write(json.dumps(row, sort_keys=True) + "\n")


def stage_messages(wf: dict, tasks: list[dict], s: int, outs: dict[str, str], wid: str) -> list[dict]:
    if wf["independent"]:
        up = {} if s == 0 else ({"planner": filler(wid, 1)} if s == 1 else
                                {"planner": filler(wid, 2), "executor": filler(wid, 3)})
        return build_messages(LAYOUT, STAGES[s], tasks[s], up)
    return build_messages(LAYOUT, STAGES[s], tasks[0], outs)


def chars(msgs: list[dict]) -> int:
    return sum(len(m["content"]) for m in msgs)


def app_info(wf: dict, tasks: list[dict], wid: str) -> AppInfo:
    """Application knowledge before submission: own prompt sizes, declared caps, independence, shared documents."""
    if wf["independent"]:
        pc = [chars(stage_messages(wf, tasks, s, {}, wid)) for s in range(N_STAGES)]
    else:
        pc = [chars(stage_messages(wf, tasks, 0, {}, wid))]
    t0 = tasks[0]
    return AppInfo(N_STAGES, [wf["out"]] * N_STAGES, pc, wf["independent"], tuple(t0.get("shared_doc_ids", ())),
                   t0.get("shared_chars", 0))


def run_workflow(cfg: RunCfg, wf: dict, info: WfInfo, tasks: list[dict], on_req_end=None) -> dict:
    outs: dict[str, str] = {}
    parent, t_first_start, status, toks = None, None, "completed", []
    for s in range(N_STAGES):
        msgs = stage_messages(wf, tasks, s, outs, info.wid)
        info.stage = s
        with cfg.stats.lock:
            cfg.stats.inflight_req += 1
        g = cfg.client.chat(msgs, wf["real_out"][s], temperature=0.0, seed=cfg.seed, fixed_output=True)
        t_first_start = t_first_start or g.t_start
        ok = g.status == "ok"
        itl = g.itl()
        cfg.stats.on_request_end(g.t_end, g.ttft_ms, itl["itl_p50_ms"], g.prompt_tokens, chars(msgs), ok, info.cls,
                                 g.completion_tokens or 0)
        toks.append((g.prompt_tokens, g.completion_tokens))
        rid = uuid.uuid4().hex[:16]
        cfg.write("request_ledger.jsonl", {
            "request_id": rid, "workflow_id": info.wid, "cls": info.cls, "role": STAGES[s], "order": s,
            "parent_request_id": None if wf["independent"] else parent, "independent": wf["independent"],
            "layout": LAYOUT, "input_tokens": g.prompt_tokens, "output_tokens": g.completion_tokens,
            "cached_tokens": g.cached_tokens, "prompt_chars": chars(msgs), "t_start": g.t_start, "t_first": g.t_first,
            "t_end": g.t_end, "ttft_ms": g.ttft_ms, "e2e_ms": g.e2e_ms, "status": g.status, "error": g.error,
            "finish_reason": g.finish_reason, "max_tokens": wf["real_out"][s], "declared_cap": wf["out"], **itl})
        cfg.write("request_manifest.jsonl", {"request_id": rid, "workflow_id": info.wid, "role": STAGES[s],
                                             "messages": msgs, "output_text": g.text})
        if on_req_end:
            on_req_end(info, s, g.ttft_ms)
        if not ok:
            status = "error"
            break
        outs[STAGES[s]] = g.text
        parent = rid
    if status == "completed" and not wf["independent"] and all(p is not None for p, _ in toks):
        cfg.stats.on_chain_verifier(toks[0][0], (toks[0][1] or 0) + (toks[1][1] or 0), toks[2][0])
    info.done = True
    t_end = time.time()
    row = {"workflow_id": info.wid, "i": wf["i"], "cls": info.cls, "phase": wf["phase"], "t_offer": wf["t"],
           "doc_words": wf["doc_words"], "out_cap": wf["out"], "real_out": wf["real_out"], "share": wf["share"],
           "independent": wf["independent"], "arrival": info.arrival, "admitted": info.admitted,
           "t_first_start": t_first_start, "t_end": t_end, "status": status, "stages_done": len(outs),
           "latency_s": t_end - info.arrival, "admit_wait_s": (info.admitted or info.arrival) - info.arrival,
           "task_ids": [t["task_id"] for t in tasks]}
    cfg.write("workflows.jsonl", row)
    return row


class Dispatcher:
    """Open-loop admission: arrivals queue here; the controller decides from an Observation. The scheduler trace is
    written on every admission and at least once per second (controller state for recovery analysis)."""

    def __init__(self, cfg: RunCfg, policy: Policy, server_view=None, max_workers: int = 256):
        if server_view is not None and not has_engine(cfg.mode):
            raise ValueError("server view must not exist without engine telemetry")
        self.cfg, self.policy, self.sv = cfg, policy, server_view
        self.pending: list[tuple[WfInfo, dict, list[dict]]] = []
        self.running: list[WfInfo] = []
        self.cond = threading.Condition()
        self.pool = ThreadPoolExecutor(max_workers)
        self.overhead_s, self.decisions, self.stop, self._last_log = 0.0, 0, False, 0.0
        self._t = threading.Thread(target=self._loop, daemon=True)

    def obs(self) -> Observation:
        server = self.sv.get() if self.sv is not None else None
        return Observation(self.cfg.mode, time.time(), self.cfg.stats, list(self.running), server)

    def submit(self, info: WfInfo, wf: dict, tasks: list[dict]) -> None:
        with self.cond:
            self.pending.append((info, wf, tasks))
            self.cond.notify()

    def _req_end(self, info, stage, ttft):
        self.policy.on_request_end(info, stage, ttft, self.obs())
        with self.cond:
            self.cond.notify()

    def _run(self, info, wf, tasks):
        try:
            run_workflow(self.cfg, wf, info, tasks, self._req_end)
        finally:
            with self.cond:
                self.running.remove(info)
                self.cfg.stats.inflight_wf -= 1
                self.cond.notify()

    def _loop(self) -> None:
        with self.cond:
            while not self.stop:
                o = self.obs()
                admit = []
                if self.pending:
                    t0 = time.perf_counter()
                    admit, _ = self.policy.decide([i for i, _, _ in self.pending], o)
                    self.overhead_s += time.perf_counter() - t0
                    self.decisions += 1
                ids = {w.wid for w in admit}
                if ids or o.now - self._last_log >= 1.0:
                    self._last_log = o.now
                    self.cfg.write("sched_trace.jsonl", {
                        "t": o.now, "admit": sorted(ids), "pending": len(self.pending), "running": len(self.running),
                        "server": o.server, "ttft_ewma_ms": o.client.ttft_ewma_ms, "state": self.policy.state(o)})
                if ids:
                    keep = []
                    for info, wf, tasks in self.pending:
                        if info.wid in ids:
                            info.admitted = time.time()
                            self.running.append(info)
                            self.cfg.stats.inflight_wf += 1
                            self.pool.submit(self._run, info, wf, tasks)
                        else:
                            keep.append((info, wf, tasks))
                    self.pending = keep
                self.cond.wait(0.05)

    def start(self):
        self._t.start()

    def shutdown(self, drain_cap_s: float) -> dict:
        deadline = time.time() + drain_cap_s
        while time.time() < deadline:
            with self.cond:
                if not self.pending and not self.running:
                    break
            time.sleep(0.2)
        with self.cond:
            self.stop = True
            left, late = list(self.pending), [w.wid for w in self.running]
            self.pending = []
            self.cond.notify()
        for info, wf, _ in left:
            self.cfg.write("workflows.jsonl", {"workflow_id": info.wid, "i": wf["i"], "cls": info.cls,
                                               "phase": wf["phase"], "t_offer": wf["t"], "arrival": info.arrival,
                                               "status": "incomplete_pending", "t_end": time.time()})
        self.pool.shutdown(wait=True)
        return {"incomplete_pending": len(left), "running_at_cap": late, "decisions": self.decisions,
                "overhead_s": self.overhead_s}


def make_info(cfg: RunCfg, wf: dict, tasks: list[dict], now: float) -> WfInfo:
    wid = f"{cfg.seed}-{wf['i']:05d}"
    return WfInfo(wid, wf["cls"], now, app_info(wf, tasks, wid) if has_app(cfg.mode) else None)


def open_loop(cfg: RunCfg, tr: list[dict], policy: Policy, drain_cap_s: float, server_view=None) -> dict:
    tasks = [tasks_for(cfg.seed, wf) for wf in tr]  # built before the clock starts (no generation lag)
    d = Dispatcher(cfg, policy, server_view)
    d.start()
    t0 = time.time()
    lag = 0.0
    for wf, tk in zip(tr, tasks, strict=True):
        delay = t0 + wf["t"] - time.time()
        if delay > 0:
            time.sleep(delay)
        now = time.time()
        lag = max(lag, now - (t0 + wf["t"]))
        d.submit(make_info(cfg, wf, tk, now), wf, tk)
    summ = d.shutdown(drain_cap_s)
    return summ | {"offered": len(tr), "t0": t0, "max_arrival_lag_s": round(lag, 3)}


def isolated(cfg: RunCfg, tr: list[dict]) -> dict:
    """c = 1: the trace's workflows run back to back; arrival = admission = start (SLO and volume reference)."""
    for wf in tr:
        tk = tasks_for(cfg.seed, wf)
        now = time.time()
        info = make_info(cfg, wf, tk, now)
        info.admitted = now
        run_workflow(cfg, wf, info, tk)
    return {"offered": len(tr)}
