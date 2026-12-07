"""E1.6 workflow topologies on one shared endpoint, one workflow at a time (docs/e1_6/topology_design.md).

T1 sequential : Planner -> Executor -> Verifier                                   (E1 W2, reference)
T2 parallel   : Planner -> k Executors in parallel -> Verifier over all k candidates (E1 W6 generalised)
                mode "decompose": branch i works on part i of the plan (matched work: each branch gets E/k tokens)
                mode "redundant": k independent candidates, sampled (natural regime; E1 W6)
                context "shared": every branch sees all documents; "partition": branch i sees document part i
T3 loop       : Planner -> (Executor -> Verifier) x n; iteration > 1 revises with the previous verdict visible
                matched=True splits the executor/verifier token budget over the n iterations
T4 hybrid     : Planner -> (k Executors in parallel -> Verifier) x n; exploratory pilot only (owner, T16-D08).
                Round > 1: every branch revises with the previous candidates and verdict visible. matched=True
                splits E over k x n branch-rounds and V over n rounds.

Output lengths: `out` = {"planner": P, "executor": E, "verifier": V} gives *workflow totals* in fixed-length mode
(synthetic, ignore_eos). In natural mode (`out` is None) MAFB max_tokens (768) and JSON schemas apply.

Every request writes one ledger row (E1 schema + node fields) and one manifest row (exact messages, output).
Every workflow writes one row to workflows.jsonl with wall time, critical path and token totals.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from e1 import roles
from e16.prompts import REVISE_NOTE, build

MAX_TOKENS = 768  # MAFB p14_qwen7b_chain, every role (E1 E-D05)
TOPOLOGIES = ("T1", "T2", "T3", "T4")


@dataclass
class Ctx:
    client: object
    out_dir: Path
    layout: str = "P3"
    seed: int = 0
    exec_temperature: float = 0.0  # T2 redundant uses 0.7 with distinct seeds (E1 W6)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def __post_init__(self):
        self.out_dir.mkdir(parents=True, exist_ok=True)

    def write(self, name: str, row: dict) -> None:
        with self._lock, (self.out_dir / name).open("a") as f:
            f.write(json.dumps(row, sort_keys=True) + "\n")


@dataclass(frozen=True)
class Spec:
    topology: str = "T1"
    k: int = 1
    n: int = 1
    mode: str = "decompose"  # T2: decompose | redundant
    context: str = "shared"  # T2: shared | partition
    matched: bool = True  # fixed-length: split totals over branches (T2) / iterations (T3)
    out: tuple | None = None  # (P, E, V) workflow totals in fixed-length mode; None = natural

    def __post_init__(self):
        assert self.topology in TOPOLOGIES
        assert self.k >= 1 and self.n >= 1
        assert self.mode in ("decompose", "redundant") and self.context in ("shared", "partition")
        if self.topology not in ("T2", "T4"):
            assert self.k == 1 and self.context == "shared"
        if self.topology not in ("T3", "T4"):
            assert self.n == 1
        if self.topology == "T4":
            assert self.k >= 2 and self.n >= 2 and self.mode == "decompose"

    def label(self) -> str:
        t = self.topology
        if t == "T2":
            t += f"k{self.k}" + ("r" if self.mode == "redundant" else "") + ("p" if self.context == "partition" else "")
        if t == "T3":
            t += f"n{self.n}" + ("" if self.matched else "u")
        if t == "T4":
            t += f"k{self.k}n{self.n}" + ("p" if self.context == "partition" else "") + ("" if self.matched else "u")
        return t


def split(total: int, parts: int) -> list[int]:
    """Integer split that preserves the total exactly."""
    q, r = divmod(total, parts)
    return [q + (1 if i < r else 0) for i in range(parts)]


def partition_task(task: dict, k: int) -> list[dict]:
    """Branch-local tasks: the documents ("[i] ..." blocks) dealt into k contiguous parts."""
    docs = [d for d in (task.get("documents") or "").split("\n\n[") if d]
    docs = [docs[0]] + ["[" + d for d in docs[1:]] if docs else []
    if len(docs) < k:
        raise ValueError(f"{len(docs)} documents cannot be partitioned {k} ways")
    sizes = split(len(docs), k)
    out, i = [], 0
    for s in sizes:
        out.append({**task, "documents": "\n\n".join(docs[i:i + s])})
        i += s
    return out


class Workflow:
    def __init__(self, ctx: Ctx, spec: Spec, task: dict, run_meta: dict):
        self.ctx, self.spec, self.task = ctx, spec, task
        self.wid = uuid.uuid4().hex[:12]
        self.meta = run_meta
        self.inflight = 0
        self.peak_inflight = 0
        self._lk = threading.Lock()
        self.nodes: list[dict] = []

    def call(self, node: str, role: str, task: dict, history: list, note: str | None, out_tokens: int | None,
             depends: list[str], depth: int, branch: int | None = None, iteration: int | None = None,
             temperature: float = 0.0, seed: int | None = None) -> tuple[str, str]:
        msgs = build(self.ctx.layout, role, task, history, note)
        fixed = out_tokens is not None
        mt = out_tokens if fixed else MAX_TOKENS
        rf = None if fixed or task.get("synthetic") else roles.response_format(role)
        with self._lk:
            self.inflight += 1
            self.peak_inflight = max(self.peak_inflight, self.inflight)
            conc = self.inflight
        g = self.ctx.client.chat(msgs, mt, temperature=temperature, seed=self.ctx.seed if seed is None else seed,
                                 fixed_output=fixed, response_format=rf)
        with self._lk:
            self.inflight -= 1
        rid = uuid.uuid4().hex[:16]
        led = {"request_id": rid, "workflow_id": self.wid, "task_id": self.task["task_id"], "node": node,
               "role": role, "depth": depth, "branch": branch, "iteration": iteration, "depends_on": depends,
               "topology": self.spec.label(), "layout": self.ctx.layout, "inflight_at_start": conc,
               "input_tokens": g.prompt_tokens, "output_tokens": g.completion_tokens, "cached_tokens": g.cached_tokens,
               "t_start": g.t_start, "t_first": g.t_first, "t_end": g.t_end, "ttft_ms": g.ttft_ms, "e2e_ms": g.e2e_ms,
               "status": g.status, "finish_reason": g.finish_reason, "error": g.error, "temperature": temperature,
               "max_tokens": mt, "fixed_output": fixed, "json_schema": rf is not None,
               "synthetic": bool(task.get("synthetic")), **self.meta}
        self.ctx.write("request_ledger.jsonl", led)
        self.ctx.write("request_manifest.jsonl", {"request_id": rid, "workflow_id": self.wid, "node": node,
                                                  "messages": msgs, "output_text": g.text})
        self.nodes.append(led)
        return rid, g.text

    # ---- topologies -------------------------------------------------------------------------------------------
    def run(self) -> dict:
        s, t0 = self.spec, time.time()
        P, E, V = s.out if s.out else (None, None, None)
        pid, plan = self.call("planner", "planner", self.task, [], None, P, [], 0)
        hist = [("planner", plan)]
        if s.topology == "T1":
            eid, cand = self.call("executor", "executor", self.task, hist, None, E, [pid], 1)
            _, ver = self.call("verifier", "verifier", self.task, hist + [("executor", cand)], None, V, [eid], 2)
            outputs = {"planner": plan, "executor": cand, "verifier": ver}
        elif s.topology == "T2":
            outputs = self._fanout(pid, plan, E, V)
        elif s.topology == "T3":
            outputs = self._loop(pid, plan, E, V)
        else:
            outputs = self._hybrid(pid, plan, E, V)
        t1 = time.time()
        row = self.summary(t0, t1)
        self.ctx.write("workflows.jsonl", row)
        return {"workflow_id": self.wid, "outputs": outputs, **row}

    def _fanout(self, pid: str, plan: str, E: int | None, V: int | None) -> dict:
        s, k = self.spec, self.spec.k
        tasks = partition_task(self.task, k) if s.context == "partition" else [self.task] * k
        e_out = split(E, k) if (E is not None and s.matched) else [E] * k
        red = s.mode == "redundant"
        temp = self.ctx.exec_temperature if red else 0.0
        notes = [None if red else f"You are executor branch {i + 1} of {k}: carry out part {i + 1} of the plan."
                 for i in range(k)]
        with ThreadPoolExecutor(k) as ex:
            futs = [ex.submit(self.call, f"executor_{i}", "executor", tasks[i], [("planner", plan)], notes[i],
                              e_out[i], [pid], 1, i, None, temp, self.ctx.seed + i + 1 if red else None)
                    for i in range(k)]
            res = [f.result() for f in futs]
        cands = [t for _, t in res]
        _, ver = self.call("verifier", "verifier", self.task, [("planner", plan), ("executor", cands)], None, V,
                           [r for r, _ in res], 2)
        return {"planner": plan, "executor": cands, "verifier": ver}

    def _loop(self, pid: str, plan: str, E: int | None, V: int | None) -> dict:
        s, n = self.spec, self.spec.n
        e_out = split(E, n) if (E is not None and s.matched) else [E] * n
        v_out = split(V, n) if (V is not None and s.matched) else [V] * n
        hist: list = [("planner", plan)]
        dep, cand, ver, depth = pid, None, None, 1
        for it in range(n):
            note = REVISE_NOTE if it else None
            eid, cand = self.call(f"executor_it{it + 1}", "executor", self.task, list(hist), note, e_out[it], [dep],
                                  depth, None, it + 1)
            hist.append(("executor", cand, note))
            vid, ver = self.call(f"verifier_it{it + 1}", "verifier", self.task, list(hist), None, v_out[it], [eid],
                                 depth + 1, None, it + 1)
            hist.append(("verifier", ver))
            dep, depth = vid, depth + 2
        return {"planner": plan, "executor": cand, "verifier": ver, "history": hist}

    def _hybrid(self, pid: str, plan: str, E: int | None, V: int | None) -> dict:
        s, k, n = self.spec, self.spec.k, self.spec.n
        tasks = partition_task(self.task, k) if s.context == "partition" else [self.task] * k
        e_out = split(E, k * n) if (E is not None and s.matched) else [E] * (k * n)
        v_out = split(V, n) if (V is not None and s.matched) else [V] * n
        hist: list = [("planner", plan)]
        deps, depth, cands, ver = [pid], 1, [], None
        for it in range(n):
            base = f"You are executor branch {{}} of {k}: carry out part {{}} of the plan."
            notes = [base.format(i + 1, i + 1) + ("\n\n" + REVISE_NOTE if it else "") for i in range(k)]
            with ThreadPoolExecutor(k) as ex:
                futs = [ex.submit(self.call, f"executor_it{it + 1}_{i}", "executor", tasks[i], list(hist), notes[i],
                                  e_out[it * k + i], list(deps), depth, i, it + 1) for i in range(k)]
                res = [f.result() for f in futs]
            cands = [x for _, x in res]
            hist.append(("executor", cands))
            vid, ver = self.call(f"verifier_it{it + 1}", "verifier", self.task, list(hist), None, v_out[it],
                                 [r for r, _ in res], depth + 1, None, it + 1)
            hist.append(("verifier", ver))
            deps, depth = [vid], depth + 2
        return {"planner": plan, "executor": cands, "verifier": ver, "history": hist}

    # ---- per-workflow summary --------------------------------------------------------------------------------
    def summary(self, t0: float, t1: float) -> dict:
        by_id = {n["request_id"]: n for n in self.nodes}
        finish: dict[str, float] = {}

        def cp(rid: str) -> float:  # longest service-time chain ending at rid (critical path, excluding waits)
            if rid not in finish:
                n = by_id[rid]
                finish[rid] = (n["t_end"] - n["t_start"]) + max((cp(d) for d in n["depends_on"]), default=0.0)
            return finish[rid]

        crit = max(cp(r) for r in by_id)
        ok = all(n["status"] == "ok" for n in self.nodes)
        tot = lambda k: sum((n[k] or 0) for n in self.nodes)
        return {"workflow_id": self.wid, "task_id": self.task["task_id"], "topology": self.spec.label(),
                "k": self.spec.k, "n": self.spec.n, "mode": self.spec.mode, "context": self.spec.context,
                "matched": self.spec.matched, "layout": self.ctx.layout, "t_start": t0, "t_end": t1,
                "wall_s": t1 - t0, "critical_path_s": crit, "orchestration_s": (t1 - t0) - crit,
                "busy_s": sum(n["t_end"] - n["t_start"] for n in self.nodes), "n_calls": len(self.nodes),
                "depth": 1 + max(n["depth"] for n in self.nodes), "peak_inflight": self.peak_inflight,
                "input_tokens": tot("input_tokens"), "output_tokens": tot("output_tokens"),
                "cached_tokens": tot("cached_tokens"), "status": "ok" if ok else "error", **self.meta}


def run_sequence(ctx: Ctx, spec: Spec, tasks: list[dict], reset=None, gap_s: float = 0.0, run_meta: dict | None = None,
                 ) -> list[dict]:
    """Single session: workflows strictly one after another. `reset` (callable) clears the prefix cache before
    each workflow, so every workflow starts cold and only intra-workflow reuse is measured."""
    out = []
    for i, t in enumerate(tasks):
        if reset:
            reset()
        if gap_s and i:
            time.sleep(gap_s)
        out.append(Workflow(ctx, spec, t, {"seq": i, **(run_meta or {})}).run())
    return out
