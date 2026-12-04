"""Multi-agent workloads W1-W6 on one shared endpoint/model instance, with per-request traces.

Logical agents keep separate role instructions and private inputs; they share only the physical model.
Each request appends one row to the request ledger (timings, tokens, cache) and one row to the request
manifest (exact messages; token ids are added post-hoc by scripts/analyze_prefix.py via /tokenize, so
tokenisation does not perturb timing).

W1 single-agent control       : one Executor-style request, no plan.
W2 sequential P -> E -> V      : the main workflow.
W3 shared-context fan-out      : K agents (planner/executor/verifier roles, no upstream outputs) on one context,
                                 issued concurrently.
W4 concurrent distinct contexts: W2 over distinct tasks, N at a time (driver).
W5 partially shared documents  : W2 over synthetic tasks whose documents overlap by a fraction f (driver).
W6 fork/join                   : Planner -> k Executors in parallel (sampled) -> Verifier over all candidates.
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
from e1.prompts import build_messages

# MultiAgentFailBench Qwen-7B chain config (p14_qwen7b_chain.yaml): max_tokens 768 for every role (E-D05).
MAX_TOKENS = {"planner": 768, "executor": 768, "verifier": 768}


@dataclass
class RunCtx:
    client: object
    condition: str  # e.g. "B04_nocache", "B05_apc_cold"
    layout: str = "P0"
    out_dir: Path = Path("results/e1/raw/tmp")
    fixed_output: int | None = None  # if set, every request generates exactly this many tokens
    gap_s: float = 0.0  # dependency interval between dependent agent steps (simulated tool/think time)
    seed: int = 0
    # MAFB output_policy server_json_schema: per-role response_format. Off in fixed-output (synthetic
    # performance) runs, where ignore_eos/min_tokens would conflict with grammar-constrained termination.
    json_schema: bool = True
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def __post_init__(self):
        self.out_dir.mkdir(parents=True, exist_ok=True)

    def log(self, ledger: dict, manifest: dict) -> None:
        with self._lock:
            with (self.out_dir / "request_ledger.jsonl").open("a") as f:
                f.write(json.dumps(ledger, sort_keys=True) + "\n")
            with (self.out_dir / "request_manifest.jsonl").open("a") as f:
                f.write(json.dumps(manifest, sort_keys=True) + "\n")


def _call(ctx: RunCtx, wf: dict, role: str, agent_id: str, messages: list[dict], order: int,
          parent: str | None, depends: list[str], temperature: float = 0.0, seed: int | None = None) -> tuple[str, str]:
    rid = uuid.uuid4().hex[:16]
    mt = ctx.fixed_output or MAX_TOKENS[role]
    rf = roles.response_format(role) if ctx.json_schema and ctx.fixed_output is None else None
    g = ctx.client.chat(messages, mt, temperature=temperature, seed=ctx.seed if seed is None else seed,
                        fixed_output=ctx.fixed_output is not None, response_format=rf)
    led = {"request_id": rid, "workflow_id": wf["workflow_id"], "workload": wf["workload"], "task_id": wf["task_id"],
           "agent_id": agent_id, "role": role, "order": order, "parent_request_id": parent, "depends_on": depends,
           "condition": ctx.condition, "layout": ctx.layout, "input_tokens": g.prompt_tokens,
           "output_tokens": g.completion_tokens, "cached_tokens": g.cached_tokens, "t_start": g.t_start,
           "t_first": g.t_first, "t_end": g.t_end, "ttft_ms": g.ttft_ms, "e2e_ms": g.e2e_ms, "status": g.status,
           "finish_reason": g.finish_reason, "error": g.error, "temperature": temperature, "max_tokens": mt, "json_schema": rf is not None,
           "concurrency": wf.get("concurrency"), "shared_fraction": wf.get("shared_fraction"), "gap_s": ctx.gap_s,
           "synthetic": wf.get("synthetic", False)}
    ctx.log(led, {"request_id": rid, "workflow_id": wf["workflow_id"], "role": role, "layout": ctx.layout,
                  "messages": messages, "output_text": g.text})
    return rid, g.text


def _wf(task: dict, workload: str, **kw) -> dict:
    return {"workflow_id": uuid.uuid4().hex[:12], "workload": workload, "task_id": task["task_id"],
            "synthetic": task.get("synthetic", False), **kw}


def run_w1(ctx: RunCtx, task: dict, **kw) -> dict:
    wf = _wf(task, "W1", **kw)
    msgs = build_messages("P1" if ctx.layout != "P0" else "P0", "executor", task, {})
    _, out = _call(ctx, wf, "executor", "executor", msgs, 0, None, [])
    return {"workflow_id": wf["workflow_id"], "outputs": {"executor": out}, "final_role": "executor"}


def run_w2(ctx: RunCtx, task: dict, **kw) -> dict:
    wf = _wf(task, kw.pop("workload", "W2"), **kw)
    outs: dict[str, str] = {}
    parent = None
    t0 = time.time()
    for order, role in enumerate(("planner", "executor", "verifier")):
        if order and ctx.gap_s:
            time.sleep(ctx.gap_s)
        msgs = build_messages(ctx.layout, role, task, outs)
        parent, outs[role] = _call(ctx, wf, role, role, msgs, order, parent, [parent] if parent else [])
    return {"workflow_id": wf["workflow_id"], "outputs": outs, "final_role": "verifier", "wall_s": time.time() - t0}


def run_w3(ctx: RunCtx, task: dict, k: int = 3, **kw) -> dict:
    wf = _wf(task, "W3", **kw)
    roles = [("planner", "executor", "verifier")[i % 3] for i in range(k)]
    with ThreadPoolExecutor(k) as ex:
        futs = [ex.submit(_call, ctx, wf, r, f"{r}_{i}", build_messages(ctx.layout, r, task, {}), 0, None, [])
                for i, r in enumerate(roles)]
        outs = {f"{r}_{i}": f.result()[1] for i, (r, f) in enumerate(zip(roles, futs))}
    return {"workflow_id": wf["workflow_id"], "outputs": outs, "final_role": None}


def run_w6(ctx: RunCtx, task: dict, k: int = 3, temperature: float = 0.7, **kw) -> dict:
    wf = _wf(task, "W6", **kw)
    pid, plan = _call(ctx, wf, "planner", "planner", build_messages(ctx.layout, "planner", task, {}), 0, None, [])
    with ThreadPoolExecutor(k) as ex:
        futs = [ex.submit(_call, ctx, wf, "executor", f"executor_{i}",
                          build_messages(ctx.layout, "executor", task, {"planner": plan}), 1, pid, [pid],
                          temperature, ctx.seed + i + 1) for i in range(k)]
        cands = [f.result() for f in futs]
    texts = [t for _, t in cands]
    msgs = build_messages(ctx.layout, "verifier", task, {"planner": plan, "executor": texts})
    _, ver = _call(ctx, wf, "verifier", "verifier", msgs, 2, cands[0][0], [c[0] for c in cands])
    return {"workflow_id": wf["workflow_id"], "outputs": {"planner": plan, "executor": texts, "verifier": ver},
            "final_role": "verifier"}


RUNNERS = {"W1": run_w1, "W2": run_w2, "W3": run_w3, "W6": run_w6}


def run_concurrent(ctx: RunCtx, tasks: list[dict], concurrency: int, workload: str = "W2", **kw) -> list[dict]:
    """Closed-loop driver: `concurrency` workflow slots, each takes the next task when its workflow ends.
    W4 = W2 over distinct tasks; W5 = W2 over overlapping-document tasks (labelled by caller)."""
    fn = RUNNERS["W2" if workload in ("W4", "W5") else workload]
    extra = {"concurrency": concurrency, **kw}
    if workload in ("W4", "W5"):
        extra["workload"] = workload
    with ThreadPoolExecutor(concurrency) as ex:
        return list(ex.map(lambda t: {"task_id": t["task_id"], **fn(ctx, t, **extra)}, tasks))


def role_instructions() -> dict:
    return {r: roles.template(r) for r in roles.ROLES}
