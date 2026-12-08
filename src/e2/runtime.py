"""E2 workflow runtime: one workflow, its requests sent to the GPU its static placement names.

Context layout is A2 (src/e18c/context.py, compact=True): system COMMON | shared task context + planner template |
planner output | then append-only turns, each role's full template sent once, later turns a compact reference.
A request runs as soon as its dependencies finish (as in E1.6); placement changes only where it runs.

Topologies (node names in src/e2/placement.py):
  T1  planner -> executor -> verifier
  T2  planner -> k executors (branch notes) -> verifier over all k candidates
  T3  planner -> (executor -> verifier) x n; rounds > 1 revise with the verdict visible
  T4  planner -> (k executors -> verifier) x n
  MR  map-reduce: planner -> k mappers, each with its own long document slice in its private note -> reducer
      (the verifier) over the k summaries only (slices never enter the shared history)
Natural cells (M6): MAFB JSON outputs, max_tokens = min(768, 4096 - prompt); executor i is assigned evidence
partition i (document indices) by its note; the shared context stays identical so the prefix is shareable.
"""

from __future__ import annotations

import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from e1 import roles
from e1.prompts import COMMON, _shared
from e2.placement import assign
from e16.prompts import REVISE_NOTE
from e18c.context import Context, Turn

MAXLEN, NAT_CAP, NAT_MIN = 4096, 768, 64


def branch_note(i: int, k: int, extra: str | None = None) -> str:
    s = f"You are executor branch {i + 1} of {k}: carry out part {i + 1} of the plan."
    return s + ("\n\n" + extra if extra else "")


def doc_partition_note(task: dict, i: int, k: int) -> str | None:
    """Natural decomposition: executor i focuses on a contiguous partition of the task's documents."""
    n = (task.get("documents") or "").count("\n\n[") + 1 if task.get("documents") else 0
    if n < k:
        return None
    q, r = divmod(n, k)
    lo = i * q + min(i, r) + 1
    hi = lo + q + (1 if i < r else 0) - 1
    return f"Your evidence partition: documents [{lo}] to [{hi}]. Base your part on them."


class Workflow:
    def __init__(self, clients: dict, cell, task: dict, placement: str, meta: dict, slices: list[str] | None = None):
        self.cli, self.c, self.task, self.pl = clients, cell, task, placement
        self.gpu = assign(cell.topo, placement, cell.k, cell.n, list(cell.E) or None)
        self.meta = meta
        self.slices = slices or []
        self.wid = uuid.uuid4().hex[:12]
        self.ledger: list[dict] = []
        self.manifest: list[dict] = []
        self.nodes: dict[str, str] = {}
        self.lock = threading.Lock()
        self.tok_s = 0.0

    # ---- one request -------------------------------------------------------------------------------------------
    def call(self, node: str, role: str, msgs: list[dict], fixed: int | None, depends: list[str], rnd: int,
             branch: int | None = None) -> str:
        g = self.gpu[node]
        cli = self.cli[g]
        if self.c.natural:
            t = time.time()
            n = len(cli.tokenize(msgs))
            with self.lock:
                self.tok_s += time.time() - t
            if MAXLEN - n < NAT_MIN:
                raise RuntimeError(f"overflow at {node}: {n}")
            mt, rf = min(NAT_CAP, MAXLEN - n), roles.response_format(role)
        else:
            mt, rf = fixed, None
        r = cli.chat(msgs, mt, temperature=0.0, seed=0, fixed_output=not self.c.natural, response_format=rf)
        row = {"workflow_id": self.wid, "node": node, "role": role, "gpu": g, "round": rnd, "branch": branch,
               "depends_on": depends, "input_tokens": r.prompt_tokens, "cached_tokens": r.cached_tokens,
               "output_tokens": r.completion_tokens, "max_tokens": mt, "t_start": r.t_start, "t_first": r.t_first,
               "t_end": r.t_end, "ttft_ms": r.ttft_ms, "e2e_ms": r.e2e_ms, "status": r.status,
               "finish_reason": r.finish_reason, "error": r.error, **self.meta}
        with self.lock:
            self.ledger.append(row)
            self.manifest.append({"workflow_id": self.wid, "node": node, "gpu": g, "messages": msgs,
                                  "output_text": r.text})
            self.nodes[node] = r.text
        if r.status != "ok":
            raise RuntimeError(f"{node}: {r.error}")
        return r.text

    def plan_msgs(self) -> list[dict]:
        return [{"role": "system", "content": COMMON},
                {"role": "user", "content": _shared(self.task) + "\n\n" +
                 roles.system_prompt("planner", self.task.get("domain", "qa"))}]

    def _stage(self, ctx: Context, r: int, deps: list[str], names: list[str], budgets: list[int | None],
               notes: list[str | None]) -> list[str]:
        k = len(names)
        with ThreadPoolExecutor(k) as ex:
            fs = [ex.submit(self.call, names[i], "executor", ctx.messages("executor", notes[i]), budgets[i], deps, r, i)
                  for i in range(k)]
            return [f.result() for f in fs]

    # ---- topologies ----------------------------------------------------------------------------------------------
    def run(self) -> dict:
        c, task = self.c, self.task
        E = list(c.E) if c.E else [None] * max(c.k * c.n, c.n, c.k, 1)
        t0 = time.time()
        plan = self.call("planner", "planner", self.plan_msgs(), c.P, [], 0)
        ctx = Context(task, plan, compact=True)
        if c.topo == "T1":
            self.call("executor", "executor", ctx.messages("executor", None), E[0], ["planner"], 1)
            ctx.turns.append(Turn("executor", None, self.nodes["executor"], 1))
            self.call("verifier", "verifier", ctx.messages("verifier", None), c.V, ["executor"], 1)
        elif c.topo in ("T2", "MR"):
            k = c.k
            names = [f"executor_{i}" for i in range(k)]
            if c.topo == "MR":
                notes = [branch_note(i, k, "Use only your document slice below; write a short summary of what in "
                                           f"it answers the task.\n\nDOCUMENT SLICE {i + 1}:\n{self.slices[i]}")
                         for i in range(k)]
            elif c.natural:
                notes = [branch_note(i, k, doc_partition_note(task, i, k)) for i in range(k)]
            else:
                notes = [branch_note(i, k) for i in range(k)]
            cands = self._stage(ctx, 1, ["planner"], names, E[:k], notes)
            ctx.turns.append(Turn("executor", None, cands, 1))
            self.call("verifier", "verifier", ctx.messages("verifier", None), c.V, names, 1)
        elif c.topo == "T3":
            dep = "planner"
            for r in range(1, c.n + 1):
                note = REVISE_NOTE if r > 1 else None
                cand = self.call(f"executor_it{r}", "executor", ctx.messages("executor", note), E[r - 1], [dep], r)
                ctx.turns.append(Turn("executor", note, cand, r))
                ver = self.call(f"verifier_it{r}", "verifier", ctx.messages("verifier", None), c.V,
                                [f"executor_it{r}"], r)
                ctx.turns.append(Turn("verifier", None, ver, r))
                dep = f"verifier_it{r}"
        elif c.topo == "T4":
            k, dep = c.k, "planner"
            for r in range(1, c.n + 1):
                names = [f"executor_it{r}_{i}" for i in range(k)]
                notes = [branch_note(i, k, REVISE_NOTE if r > 1 else None) for i in range(k)]
                cands = self._stage(ctx, r, [dep], names, E[(r - 1) * k:r * k], notes)
                ctx.turns.append(Turn("executor", None, cands, r))
                ver = self.call(f"verifier_it{r}", "verifier", ctx.messages("verifier", None), c.V, names, r)
                ctx.turns.append(Turn("verifier", None, ver, r))
                dep = f"verifier_it{r}"
        else:
            raise ValueError(c.topo)
        t1 = time.time()
        return {"t0": t0, "t1": t1, **self.summary(t0, t1)}

    # ---- per-workflow summary --------------------------------------------------------------------------------------
    def summary(self, t0: float, t1: float) -> dict:
        by = {x["node"]: x for x in self.ledger}
        fin: dict[str, float] = {}

        def cp(n: str) -> float:
            if n not in fin:
                x = by[n]
                fin[n] = (x["t_end"] - x["t_start"]) + max((cp(d) for d in x["depends_on"]), default=0.0)
            return fin[n]

        crit = max(cp(n) for n in by)
        per = {}
        for g in (1, 2):
            rows = [x for x in self.ledger if x["gpu"] == g]
            iv = sorted((x["t_start"], x["t_end"]) for x in rows)
            busy, cur = 0.0, None
            for a, b in iv:  # union of request intervals on this GPU
                if cur is None or a > cur[1]:
                    if cur:
                        busy += cur[1] - cur[0]
                    cur = [a, b]
                else:
                    cur[1] = max(cur[1], b)
            if cur:
                busy += cur[1] - cur[0]
            inp = sum(x["input_tokens"] or 0 for x in rows)
            cach = sum(x["cached_tokens"] or 0 for x in rows)
            per[g] = {"requests": len(rows), "input": inp, "cached": cach, "uncached": inp - cach,
                      "output": sum(x["output_tokens"] or 0 for x in rows), "busy_s": busy}
        ex = [x for x in self.ledger if x["role"] == "executor"]
        stage = {}
        for x in ex:
            stage.setdefault(x["round"], []).append(x)
        tail = {r: max(v["t_end"] for v in xs) - min(v["t_end"] for v in xs) for r, xs in stage.items() if len(xs) > 1}
        return {"workflow_id": self.wid, "wall_s": t1 - t0, "critical_path_s": crit,
                "orchestration_s": (t1 - t0) - crit, "n_calls": len(self.ledger), "gpus_used": sorted(
                    {x["gpu"] for x in self.ledger}), "per_gpu": per, "stage_tail_s": tail,
                "tokenize_s": self.tok_s, "assignment": self.gpu}
