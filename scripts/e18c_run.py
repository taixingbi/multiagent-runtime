"""E1.8-Context pilot runner (docs/e1_8_context_protocol.md). Runs ON the GPU node against localhost, one session,
one workflow at a time, prefix cache reset before every workflow.

  python scripts/e18c_run.py --name V01 --stage val --regime controlled --plan val
  python scripts/e18c_run.py --name P01C --stage pilot --regime controlled --plan main
  python scripts/e18c_run.py --name P01N --stage pilot --regime natural --plan main [--max-tasks 24]

Writes results/e1_8c/raw/<stage>/<name>/: workflows.jsonl, request_ledger.jsonl, request_manifest.jsonl, gpu.csv,
metrics_ts.jsonl, meta.json. Gold answers are never read here (scoring runs locally, scripts/e18c_analyze.py).
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from e1 import roles
from e1.client import MockClient, VLLMClient
from e1.prompts import COMMON, _shared
from e1.tasks import from_normalized, load_tasks, synthetic_task
from e1.telemetry import GpuSampler, MetricsPoller, base_url_from_env, parse
from e16.prompts import REVISE_NOTE
from e18c.context import PROBE_INSTR, SUMMARIZER_INSTR, Context, Turn

ET = ZoneInfo("America/New_York")
MAXLEN, NAT_CAP, NAT_MIN = 4096, 768, 64
SUM_FIXED, SUM_NAT = 128, 256
COMPACT_VERIFIER_EST = 60  # tokens of a compact verifier turn header (projection only)
STRATS = {"A": {"compact": False}, "A2": {"compact": True}, "B1": {"compact": True, "window": 1},
          "C2": {"compact": True, "every": 2}, "D80": {"compact": True, "tau": 0.8}, "D60": {"compact": True, "tau": 0.6}}
LC, LH = "vllm:prompt_tokens_by_source_total[local_compute]", "vllm:prompt_tokens_by_source_total[local_cache_hit]"
COUNTERS = (LC, LH, "vllm:prompt_tokens_total", "vllm:generation_tokens_total", "vllm:num_preemptions_total",
            "vllm:request_prefill_time_seconds_sum")


class Overflow(Exception):
    pass


class WF:
    def __init__(self, cli, task, strat, cell, seed, ledger, manifest, mock):
        self.cli, self.task, self.s, self.cell, self.seed = cli, task, STRATS[strat], cell, seed
        self.strat, self.ledger, self.manifest, self.mock = strat, ledger, manifest, mock
        self.wid = uuid.uuid4().hex[:12]
        self.nat = cell["out"] is None
        self.tok_s = 0.0
        self.comp = []  # compression records
        self.after_change = False
        self.lock = threading.Lock()
        self.code = f"KX-{random.Random(seed * 7 + 18).randint(1000, 9999)}"

    def ntok(self, msgs) -> int:
        t = time.time()
        n = len(self.cli.tokenize(msgs))
        with self.lock:
            self.tok_s += time.time() - t
        return n

    def call(self, node, role, msgs, fixed, rnd, kind="agent", max_nat=NAT_CAP):
        n = self.ntok(msgs)
        if fixed is not None:
            if n + fixed > MAXLEN:
                raise Overflow(node)
            mt = fixed
        else:
            if MAXLEN - n < NAT_MIN:
                raise Overflow(node)
            mt = min(max_nat, MAXLEN - n)
        rf = roles.response_format(role) if (self.nat and kind == "agent") else None
        g = self.cli.chat(msgs, mt, temperature=0.0, seed=0, fixed_output=fixed is not None, response_format=rf)
        row = {"workflow_id": self.wid, "strategy": self.strat, "cell": self.cell["id"], "seed": self.seed,
               "task_id": self.task["task_id"], "node": node, "role": role, "kind": kind, "round": rnd,
               "prompt_tokens_local": n, "input_tokens": g.prompt_tokens, "cached_tokens": g.cached_tokens,
               "output_tokens": g.completion_tokens, "max_tokens": mt, "t_start": g.t_start, "t_first": g.t_first,
               "t_end": g.t_end, "ttft_ms": g.ttft_ms, "e2e_ms": g.e2e_ms, "status": g.status, "error": g.error,
               "after_change": self.after_change and kind == "agent"}
        if kind == "agent":
            self.after_change = False
        with self.lock:
            self.ledger.append(row)
            self.manifest.append({"workflow_id": self.wid, "node": node, "messages": msgs, "output_text": g.text})
        if g.status != "ok":
            raise RuntimeError(f"{node}: {g.error}")
        return g.text, n

    def summarize(self, ctx, rnd):
        t = time.time()
        msgs = ctx.messages(None, None, final_instr=SUMMARIZER_INSTR)
        fixed = None if self.nat else SUM_FIXED
        text, n = self.call(f"summarizer_r{rnd}", "summarizer", msgs, fixed, rnd, kind="summarizer", max_nat=SUM_NAT)
        out_t = self.ledger[-1]["output_tokens"]
        ctx.compress(text)
        self.after_change = True
        self.comp.append({"before_round": rnd, "s": time.time() - t, "in": n, "out": out_t})

    def run(self) -> dict:
        c, s, task = self.cell, self.s, self.task
        P, E, V = c["out"] if c["out"] else (None, None, None)
        k = c.get("k", 1)
        t0 = time.time()
        rounds, overflow, final_nodes = 0, None, {}
        e_obs, v_obs = [0], [0]
        plan_msgs = [{"role": "system", "content": COMMON},
                     {"role": "user", "content": _shared(task) + "\n\n" + roles.system_prompt("planner", task.get(
                         "domain", "qa"))}]
        ctx = None
        try:
            plan, _ = self.call("planner", "planner", plan_msgs, P, 0)
            final_nodes["planner"] = plan
            ctx = Context(task, plan, compact=s["compact"])
            for r in range(1, c["n"] + 1):
                if r > 1:
                    if s.get("window"):
                        ctx.window(s["window"])
                        self.after_change = True
                    elif s.get("every") and (r - 1) % s["every"] == 0:
                        self.summarize(ctx, r)
                    elif s.get("tau"):
                        e_est = E if E is not None else max(e_obs)
                        v_est = V if V is not None else max(v_obs)
                        proj = self.ntok(ctx.messages("executor", REVISE_NOTE)) + e_est + COMPACT_VERIFIER_EST + v_est
                        if proj > s["tau"] * MAXLEN:
                            self.summarize(ctx, r)
                code_note = f"Reference code for this task: {self.code}. Keep it; later rounds may need it."
                if k == 1:
                    note = code_note if r == 1 else REVISE_NOTE
                    cand, _ = self.call(f"executor_it{r}", "executor", ctx.messages("executor", note), E, r)
                    final_nodes[f"executor_it{r}"] = cand
                    ctx.turns.append(Turn("executor", note, cand, r))
                    e_obs.append(self.ledger[-1]["output_tokens"] or 0)
                else:
                    e_i = None if E is None else E // k
                    notes = [f"You are executor branch {i + 1} of {k}: carry out part {i + 1} of the plan."
                             + ("\n\n" + (code_note if r == 1 else REVISE_NOTE)) for i in range(k)]
                    with ThreadPoolExecutor(k) as ex:
                        fs = [ex.submit(self.call, f"executor_it{r}_{i}", "executor",
                                        ctx.messages("executor", notes[i]), e_i, r) for i in range(k)]
                        cands = [f.result()[0] for f in fs]
                    for i, x in enumerate(cands):
                        final_nodes[f"executor_it{r}_{i}"] = x
                    ctx.turns.append(Turn("executor", None, cands, r))
                ver, _ = self.call(f"verifier_it{r}", "verifier", ctx.messages("verifier", None), V, r)
                final_nodes[f"verifier_it{r}"] = ver
                ctx.turns.append(Turn("verifier", None, ver, r))
                v_obs.append(self.ledger[-1]["output_tokens"] or 0)
                rounds = r
        except Overflow as e:
            overflow = str(e)
        t1 = time.time()
        return {"t0": t0, "t1": t1, "rounds": rounds, "overflow": overflow, "ctx": ctx, "nodes": final_nodes}

    def probe(self, ctx) -> dict:
        """Untimed retention probe with the context a next round would get."""
        if ctx is None:
            return {"retained": False, "probe": "no_context"}
        if self.s.get("window"):
            ctx.window(self.s["window"])
        msgs = ctx.messages(None, None, final_instr=PROBE_INSTR)
        n = len(self.cli.tokenize(msgs))
        if n + 16 > MAXLEN:
            return {"retained": False, "probe": "overflow", "probe_tokens": n}
        g = self.cli.chat(msgs, 16, temperature=0.0, seed=0)
        self.ledger.append({"workflow_id": self.wid, "strategy": self.strat, "cell": self.cell["id"], "node": "probe",
                            "kind": "probe", "input_tokens": g.prompt_tokens, "cached_tokens": g.cached_tokens,
                            "output_tokens": g.completion_tokens, "t_start": g.t_start, "t_end": g.t_end,
                            "status": g.status})
        return {"retained": self.code in (g.text or ""), "probe": (g.text or "")[:60], "probe_tokens": n}


def plan_cells(regime: str, plan: str, max_tasks: int) -> list[dict]:
    if regime == "controlled":
        hi, lo = (128, 256, 64), (128, 64, 32)
        if plan == "val":
            return [{"id": "loop_hi_n4", "n": 4, "k": 1, "out": hi, "strats": ["A", "A2", "B1", "C2", "D80"],
                     "seeds": [1801]},
                    {"id": "loop_hi_n8", "n": 8, "k": 1, "out": hi, "strats": ["A", "A2"], "seeds": [1801]}]
        five = ["A", "A2", "B1", "C2", "D80"]
        return ([{"id": f"loop_hi_n{n}", "n": n, "k": 1, "out": hi, "strats": five, "seeds": [1811, 1812, 1813]}
                 for n in (2, 4, 8)]
                + [{"id": "loop_lo_n8", "n": 8, "k": 1, "out": lo, "strats": ["A", "A2", "C2", "D80", "D60"],
                    "seeds": [1811, 1812, 1813]},
                   {"id": "hyb_hi_n4", "n": 4, "k": 2, "out": hi, "strats": ["A", "A2", "C2"], "seeds": [1811, 1812]}])
    return [{"id": "nat_loop_n8", "n": 8, "k": 1, "out": None, "strats": ["A", "A2", "B1", "C2", "D80"],
             "max_tasks": 2 if plan == "val" else max_tasks}]


def natural_tasks(n_per_domain: int) -> list[dict]:
    ts = [from_normalized(r) if "input" in r else r for r in load_tasks(ROOT / "data/e1/tasks.jsonl")]
    return [t for d in ("math", "qa") for t in [x for x in ts if x["domain"] == d][:n_per_domain]]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--stage", required=True, choices=["val", "pilot", "dev"])
    ap.add_argument("--regime", required=True, choices=["controlled", "natural"])
    ap.add_argument("--plan", default="main", choices=["val", "main"])
    ap.add_argument("--max-tasks", type=int, default=24)
    ap.add_argument("--seed", type=int, default=1800)
    ap.add_argument("--gap", type=float, default=0.3)
    ap.add_argument("--mock", action="store_true")
    a = ap.parse_args()
    out = ROOT / "results/e1_8c" / ("_mock" if a.mock else f"raw/{a.stage}") / a.name
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} exists and is not empty")
    out.mkdir(parents=True, exist_ok=True)
    url = None if a.mock else base_url_from_env()
    cli = MockClient() if a.mock else VLLMClient(url, timeout=600)
    rnd = random.Random(a.seed)
    jobs = []  # (cell, task, seed, strategy order)
    for c in plan_cells(a.regime, a.plan, a.max_tasks):
        if a.regime == "controlled":
            for sd in c["seeds"]:
                jobs.append((c, synthetic_task(300, sd, n_docs=1), sd))
        else:
            for t in natural_tasks(c["max_tasks"] // 2):
                jobs.append((c, t, 0))
    rnd.shuffle(jobs)
    sampler = poller = None
    if not a.mock:
        sampler = GpuSampler(out / "gpu.csv", period_ms=100)
        poller = MetricsPoller(VLLMClient(url), out / "metrics_ts.jsonl", period_s=0.25)
        sampler.start()
        poller.start()
    meta = {"name": a.name, "stage": a.stage, "regime": a.regime, "plan": a.plan, "args": vars(a),
            "git": os.environ.get("E1_GIT", ""), "start_et": datetime.now(ET).isoformat(timespec="seconds"),
            "client_host": "gpu-node-1 (localhost)" if os.environ.get("E1_NODE_LOCAL") == "1" else "local"}
    T0 = time.time()
    n_err = 0
    with (out / "workflows.jsonl").open("w") as fw, (out / "request_ledger.jsonl").open("w") as fl, \
            (out / "request_manifest.jsonl").open("w") as fm:
        for ji, (c, task, sd) in enumerate(jobs):
            order = c["strats"][:]
            rnd.shuffle(order)
            for pos, s in enumerate(order):
                cli.reset_prefix_cache()
                time.sleep(a.gap)
                m0 = parse(cli.metrics_text()) if not a.mock else {}
                led, man = [], []
                wf = WF(cli, task, s, c, sd, led, man, a.mock)
                status, err = "ok", None
                try:
                    res = wf.run()
                except Exception as e:  # noqa: BLE001 - infrastructure failure, recorded and counted
                    status, err, res = "error", repr(e)[:300], {"t0": time.time(), "t1": time.time(), "rounds": 0,
                                                                  "overflow": None, "ctx": None, "nodes": {}}
                    n_err += 1
                m1 = parse(cli.metrics_text()) if not a.mock else {}
                pr = wf.probe(res["ctx"]) if status == "ok" else {"retained": False, "probe": "error"}
                agent = [x for x in led if x.get("kind") == "agent"]
                row = {"workflow_id": wf.wid, "cell": c["id"], "n": c["n"], "k": c.get("k", 1),
                       "out": c["out"], "strategy": s, "seed": sd, "task_id": task["task_id"],
                       "domain": task.get("domain"), "order_pos": pos, "status": status, "error": err,
                       "t0": res["t0"], "t1": res["t1"], "e2e_s": res["t1"] - res["t0"], "rounds": res["rounds"],
                       "completed": res["rounds"] == c["n"] and res["overflow"] is None, "overflow_at": res["overflow"],
                       "tokenize_s": wf.tok_s, "compressions": wf.comp,
                       "compress_s": sum(x["s"] for x in wf.comp),
                       "input_tokens": sum((x["input_tokens"] or 0) for x in led if x.get("kind") != "probe"),
                       "cached_tokens": sum((x["cached_tokens"] or 0) for x in led if x.get("kind") != "probe"),
                       "output_tokens": sum((x["output_tokens"] or 0) for x in led if x.get("kind") != "probe"),
                       "peak_prompt": max((x["prompt_tokens_local"] for x in agent), default=0),
                       "server": {k_: (m1.get(k_, 0) - m0.get(k_, 0)) if k_ in m1 else None for k_ in COUNTERS},
                       "code": wf.code, **pr, "nodes": res["nodes"]}
                fw.write(json.dumps(row, default=str) + "\n")
                for x in led:
                    fl.write(json.dumps(x, default=str) + "\n")
                for x in man:
                    fm.write(json.dumps(x, default=str) + "\n")
                fw.flush()
                fl.flush()
                fm.flush()
            print(json.dumps({"job": ji + 1, "of": len(jobs), "cell": c["id"], "elapsed_s": round(time.time() - T0, 1)}),
                  flush=True)
    for x in (poller, sampler):
        if x:
            x.stop()
    meta |= {"end_et": datetime.now(ET).isoformat(timespec="seconds"), "wall_s": round(time.time() - T0, 1),
             "errors": n_err}
    (out / "meta.json").write_text(json.dumps(meta, indent=1, sort_keys=True))
    print(json.dumps({"name": a.name, "wall_s": meta["wall_s"], "errors": n_err}))
    if n_err:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
