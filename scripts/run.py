"""E1 run driver: one condition -> results/e1/raw/<name>/ (ledger, manifest, metrics delta, GPU samples, meta).

  uv run python scripts/run.py --name B05_apc_P0_W2_real_r1 --workload W2 --layout P0 --tasks real \
      [--limit N] [--concurrency 1] [--reset] [--warm] [--gap 0] [--doc-words 1600] [--shared-fraction 0.5] \
      [--fixed-output 64] [--k 3] [--seed 0] [--mock] [--no-gpu]

--reset : POST /reset_prefix_cache before the run (cold cache; dev-mode endpoint, E1-only use while node idle).
--warm  : run the identical request sequence once untimed-labelled as warm-up before the measured pass.
Server-side configuration is read back from vllm:cache_config_info and stored in meta.json; the endpoint URL is
never written.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from e1.client import SAMPLING_PINS, MockClient, VLLMClient
from e1.prompts import template_registry
from e1.tasks import load_tasks, synthetic_task, synthetic_w5
from e1.telemetry import GpuSampler, MetricsPoller, base_url_from_env, delta, snapshot
from e1.workflow import RUNNERS, RunCtx, run_concurrent

ET = ZoneInfo("America/New_York")


def build_tasks(a) -> list[dict]:
    if a.tasks == "real":
        ts = load_tasks(ROOT / "data/e1/tasks.jsonl")
        if a.domain:
            ts = [t for t in ts if t["domain"] == a.domain]
    elif a.workload == "W5":
        ts = synthetic_w5(a.limit or 16, a.doc_words, a.shared_fraction, seed=a.seed + 7)
    elif a.doc_words_mix:  # mixed short/long workflows, interleaved (B07 mixed workload)
        ws = [int(x) for x in a.doc_words_mix.split(",")]
        ts = [synthetic_task(ws[i % len(ws)], a.seed * 1000 + i) for i in range(a.limit or 16)]
    else:
        ts = [synthetic_task(a.doc_words, a.seed * 1000 + i) for i in range(a.limit or 16)]
    return ts[: a.limit] if a.limit else ts


def server_config(text: str) -> dict:
    for line in text.splitlines():
        if line.startswith("vllm:cache_config_info{"):
            body = line[line.index("{") + 1 : line.rindex("}")]
            return dict(kv.split("=", 1) for kv in body.replace('"', "").split(","))
    return {}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--workload", default="W2", choices=["W1", "W2", "W3", "W4", "W5", "W6"])
    ap.add_argument("--layout", default="P0", choices=["P0", "P1", "P2", "P3"])
    ap.add_argument("--tasks", default="real", choices=["real", "synthetic"])
    ap.add_argument("--domain", default=None)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--concurrency", type=int, default=1)
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--warm", action="store_true")
    ap.add_argument("--gap", type=float, default=0.0)
    ap.add_argument("--doc-words", type=int, default=1600)
    ap.add_argument("--shared-fraction", type=float, default=0.5)
    ap.add_argument("--fixed-output", type=int, default=None)
    ap.add_argument("--k", type=int, default=3)
    ap.add_argument("--doc-words-mix", default=None, help="comma list, e.g. 300,2400: tasks alternate lengths")
    ap.add_argument("--burst", type=int, default=0, help="bursty arrivals: release N workflows at once ...")
    ap.add_argument("--burst-gap", type=float, default=0.0, help="... then idle this many seconds after each burst")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--no-gpu", action="store_true")
    a = ap.parse_args()

    out = ROOT / "results/e1/raw" / ("_mock" if a.mock else "") / a.name
    if (out / "meta.json").exists():
        sys.exit(f"{out} already complete; refusing to overwrite")
    out.mkdir(parents=True, exist_ok=True)
    client = MockClient(enable_cache=os.environ.get("E1_MOCK_APC", "1") == "1") if a.mock else VLLMClient(base_url_from_env())
    tasks = build_tasks(a)
    cfg = server_config(client.metrics_text())
    meta = {"name": a.name, "args": vars(a), "n_tasks": len(tasks), "task_ids": [t["task_id"] for t in tasks],
            "server_cache_config": cfg, "sampling_pins": SAMPLING_PINS, "templates_sha256": hashlib.sha256(
                json.dumps(template_registry()).encode()).hexdigest(),  # order-preserving: key order matters (E-D12)
            "git": os.environ.get("E1_GIT") or subprocess.run(
                ["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                check=False).stdout.strip() or None,
            "client_host": "gpu-node-1 (localhost)" if os.environ.get("E1_NODE_LOCAL") == "1" else "local"}
    if a.reset:
        meta["reset_status"] = client.reset_prefix_cache()

    def go(ctx: RunCtx) -> list[dict]:
        kw = {"k": a.k} if a.workload in ("W3", "W6") else {}
        if a.burst:  # bursts of N simultaneous workflows separated by idle gaps
            out_rows = []
            for i in range(0, len(tasks), a.burst):
                out_rows += run_concurrent(ctx, tasks[i : i + a.burst], a.burst, a.workload, **kw)
                if a.burst_gap and i + a.burst < len(tasks):
                    time.sleep(a.burst_gap)
            return out_rows
        if a.concurrency > 1 or a.workload in ("W4", "W5"):
            return run_concurrent(ctx, tasks, a.concurrency, a.workload, **kw)
        return [{"task_id": t["task_id"], **RUNNERS[a.workload](ctx, t, **kw)} for t in tasks]

    if a.warm:
        go(RunCtx(client, a.name + "_warmup", a.layout, out / "warmup", a.fixed_output, a.gap, a.seed))
    sampler = None if (a.mock or a.no_gpu) else GpuSampler(out / "gpu.csv")
    # separate HTTP client so polling never shares a connection pool with measured requests
    poller = None if a.mock else MetricsPoller(VLLMClient(base_url_from_env()), out / "metrics_ts.jsonl")
    if sampler:
        sampler.start()
    if poller:
        poller.start()
    m0, t0 = snapshot(client), time.time()
    results = go(RunCtx(client, a.name, a.layout, out, a.fixed_output, a.gap, a.seed))
    t1, m1 = time.time(), snapshot(client)
    if poller:
        poller.stop()
        poller.client.close()
    if sampler:
        sampler.stop()
    client.close()
    (out / "workflows.jsonl").write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in results))
    (out / "metrics_delta.json").write_text(json.dumps({"before": m0, "after": m1, "delta": delta(m0, m1)}, indent=1))
    meta |= {"start_et": datetime.fromtimestamp(t0, ET).isoformat(timespec="seconds"),
             "end_et": datetime.fromtimestamp(t1, ET).isoformat(timespec="seconds"), "wall_s": round(t1 - t0, 2),
             "utc_end": datetime.now(UTC).isoformat(timespec="seconds")}
    meta["mock"] = a.mock
    (out / "meta.json").write_text(json.dumps(meta, indent=1, sort_keys=True))
    if a.mock:  # mock runs never enter the run index (it lists real GPU runs only)
        print(json.dumps({"name": a.name, "mock": True, "n_workflows": len(results)}))
        return
    with (ROOT / "results/e1/run_index.jsonl").open("a") as f:
        f.write(json.dumps({"name": a.name, "wall_s": meta["wall_s"], "end_et": meta["end_et"],
                            "n_tasks": len(tasks)}) + "\n")
    print(json.dumps({"name": a.name, "wall_s": meta["wall_s"], "n_workflows": len(results)}))


if __name__ == "__main__":
    main()
