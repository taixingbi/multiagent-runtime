"""E2 runner (docs/e2_experimental_protocol.md + Amendment 1). Runs ON gpu-node-1; GPU 1 and GPU 2 are reached over
the wired 10.10.10.x network (E2_G1_URL, E2_G2_URL). Single session: one workflow at a time. Before every
workflow both prefix caches are reset (then the cell's warm condition is applied); per-GPU server counters are
snapshotted around every workflow.

  python scripts/e2_run.py --stage main --cell T2k4_heavy --seed 2101 --name M1_T2k4_heavy_s2101
  python scripts/e2_run.py --stage main --cell T2k4p_natural --task-range 0:12 --name M6_a
  python scripts/e2_run.py --stage dev --cell T1_light --seed 2101 --name x --mock

Within a run, task j runs every placement of the cell in a rotated order (rotation j mod #placements).
Writes results/e2/raw/<stage>/<name>/ (mock: results/e2/_mock/<name>/): workflows.jsonl, request_ledger.jsonl,
request_manifest.jsonl, gpu1.csv (nvidia-smi on node-1; GPU 2's sampler is run by the block driver on node-2),
metrics_ts_g1.jsonl, metrics_ts_g2.jsonl, meta.json. Gold answers are never read here.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from e1.client import MockClient, VLLMClient
from e1.tasks import from_normalized, load_tasks, synthetic_document, synthetic_task
from e1.telemetry import GpuSampler, MetricsPoller, parse
from e2.cells import BY_NAME, SLICE_WORDS, Cell
from e2.runtime import Workflow

ET = ZoneInfo("America/New_York")
LC, LH = "vllm:prompt_tokens_by_source_total[local_compute]", "vllm:prompt_tokens_by_source_total[local_cache_hit]"
COUNTERS = (LC, LH, "vllm:prompt_tokens_total", "vllm:generation_tokens_total", "vllm:num_preemptions_total",
            "vllm:request_prefill_time_seconds_sum", "vllm:request_decode_time_seconds_sum")


def tasks_for(c: Cell, seed: int, rng: tuple[int, int] | None) -> list[tuple[dict, list[str]]]:
    if c.natural:
        rows = load_tasks(ROOT / "data/e1/tasks.jsonl")
        ts = [from_normalized(r) if "input" in r else r for r in rows]
        qa = [t for t in ts if t["domain"] == "qa"][: c.n_tasks]
        lo, hi = rng or (0, len(qa))
        return [(t, []) for t in qa[lo:hi]]
    out = []
    for j in range(c.n_tasks):
        t = synthetic_task(c.doc_words, seed * 100 + j, n_docs=4)
        sl = [synthetic_document(SLICE_WORDS, seed * 100000 + j * 100 + i, f"Slice {i + 1}")
              for i in range(c.k)] if c.unique_words else []
        out.append((t, sl))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True, choices=["val", "main", "dev"])
    ap.add_argument("--cell", required=True)
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--task-range", default=None, help="natural cells: lo:hi task slice")
    ap.add_argument("--placements", default=None, help="comma list, default: the cell's")
    ap.add_argument("--name", required=True)
    ap.add_argument("--gap", type=float, default=0.3)
    ap.add_argument("--mock", action="store_true")
    a = ap.parse_args()
    c = BY_NAME[a.cell]
    seed = a.seed if a.seed is not None else c.seeds[0]
    pls = a.placements.split(",") if a.placements else list(c.placements)
    rng = tuple(int(x) for x in a.task_range.split(":")) if a.task_range else None
    out = ROOT / "results/e2" / ("_mock" if a.mock else f"raw/{a.stage}") / a.name
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} exists and is not empty")
    out.mkdir(parents=True, exist_ok=True)
    if a.mock:
        cli = {1: MockClient(), 2: MockClient()}
    else:
        cli = {1: VLLMClient(os.environ.get("E2_G1_URL", "http://10.10.10.1:8000"), timeout=600),
               2: VLLMClient(os.environ.get("E2_G2_URL", "http://10.10.10.2:8000"), timeout=600)}
    jobs = tasks_for(c, seed, rng)
    samplers = []
    if not a.mock:
        samplers = [GpuSampler(out / "gpu1.csv", period_ms=100),
                    MetricsPoller(VLLMClient(cli[1].base_url), out / "metrics_ts_g1.jsonl", period_s=0.25),
                    MetricsPoller(VLLMClient(cli[2].base_url), out / "metrics_ts_g2.jsonl", period_s=0.25)]
        for s in samplers:
            s.start()
    meta = {"name": a.name, "stage": a.stage, "cell": c.name, "block": c.block, "seed": seed, "placements": pls,
            "cell_spec": c.__dict__, "task_ids": [t["task_id"] for t, _ in jobs], "git": os.environ.get("E1_GIT", ""),
            "start_et": datetime.now(ET).isoformat(timespec="seconds"), "mock": a.mock}
    T0, n_err = time.time(), 0
    snap = (lambda g: {}) if a.mock else (lambda g: parse(cli[g].metrics_text()))
    with (out / "workflows.jsonl").open("w") as fw, (out / "request_ledger.jsonl").open("w") as fl, \
            (out / "request_manifest.jsonl").open("w") as fm:
        for j, (task, slices) in enumerate(jobs):
            r = j % len(pls)
            order = pls[r:] + pls[:r]
            for pos, pl in enumerate(order):
                for g in (1, 2):
                    if a.mock:
                        cli[g] = MockClient()
                    else:
                        cli[g].reset_prefix_cache()
                time.sleep(a.gap)
                wfm = {"cell": c.name, "block": c.block, "placement": pl, "seed": seed, "task_id": task["task_id"],
                       "task_index": j, "order_pos": pos, "run": a.name}
                wf = Workflow(cli, c, task, pl, wfm, slices)
                warm = []
                for g in {"none": (), "both": (1, 2), "g1": (1,)}[c.warm]:
                    x = cli[g].chat(wf.plan_msgs(), 1, temperature=0.0, seed=0)
                    warm.append({"gpu": g, "input": x.prompt_tokens, "cached": x.cached_tokens, "status": x.status})
                m0 = {g: snap(g) for g in (1, 2)}
                status, err = "ok", None
                try:
                    res = wf.run()
                except Exception as e:  # noqa: BLE001 - infrastructure failure: recorded and counted
                    status, err, n_err = "error", repr(e)[:300], n_err + 1
                    res = {"t0": None, "t1": None}
                m1 = {g: snap(g) for g in (1, 2)}
                row = {**wfm, "workflow_id": wf.wid, "status": status, "error": err, "warm": warm, **res,
                       "server": {g: {k: (m1[g].get(k, 0) - m0[g].get(k, 0)) if k in m1[g] else None for k in COUNTERS}
                                  for g in (1, 2)},
                       "nodes": wf.nodes if c.natural else None}
                fw.write(json.dumps(row, default=str) + "\n")
                for x in wf.ledger:
                    fl.write(json.dumps(x, default=str) + "\n")
                for x in wf.manifest:
                    fm.write(json.dumps(x, default=str) + "\n")
                fw.flush()
                fl.flush()
                fm.flush()
            print(json.dumps({"task": j + 1, "of": len(jobs), "elapsed_s": round(time.time() - T0, 1)}), flush=True)
    for s in reversed(samplers):
        s.stop()
    meta |= {"end_et": datetime.now(ET).isoformat(timespec="seconds"), "wall_s": round(time.time() - T0, 1),
             "errors": n_err}
    (out / "meta.json").write_text(json.dumps(meta, indent=1, sort_keys=True, default=str))
    print(json.dumps({"name": a.name, "wall_s": meta["wall_s"], "errors": n_err}), flush=True)
    if n_err:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
