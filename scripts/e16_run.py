"""One E1.6 run: N workflows of one topology, strictly one at a time on one session (docs/e1_6/).

  uv run python scripts/e16_run.py --stage pilot --name X --topology T2 --k 4 --tasks synthetic --n-wf 10 \
      --doc-words 1200 --out 128,1024,64 --seed 901 [--layout P3] [--context partition] [--mock]

Writes results/e1_6/raw/<stage>/<name>/ (mock: results/e1_6/_mock/<name>/): request_ledger.jsonl,
request_manifest.jsonl, workflows.jsonl, gpu.csv (nvidia-smi, --gpu-ms), metrics_ts.jsonl (/metrics, --poll-s),
metrics_delta.json, meta.json. The prefix cache is reset before every workflow unless --warm.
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
from e1.tasks import from_normalized, load_tasks, synthetic_task
from e1.telemetry import GpuSampler, MetricsPoller, base_url_from_env, delta, snapshot
from e16.topology import Ctx, Spec, run_sequence

ET = ZoneInfo("America/New_York")
N_DOCS = 8  # synthetic tasks carry 8 documents so they partition evenly for k in {2, 4, 8}


def tasks_for(a) -> list[dict]:
    if a.tasks == "synthetic":
        return [synthetic_task(a.doc_words, a.seed * 1000 + i, n_docs=N_DOCS) for i in range(a.n_wf)]
    rows = load_tasks(ROOT / "data/e1/tasks.jsonl")
    ts = [from_normalized(r) if "input" in r else r for r in rows]
    if a.domain:
        ts = [t for t in ts if t["domain"] == a.domain]
    if a.per_domain:  # first N of each domain, in manifest order (pilot: a balanced small sample)
        return [t for d in ("math", "qa") for t in [x for x in ts if x["domain"] == d][: a.per_domain]]
    return ts[: a.n_wf] if a.n_wf else ts


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True, choices=["pilot", "explore", "main", "diag", "dev"])
    ap.add_argument("--name", required=True)
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--topology", required=True, choices=["T1", "T2", "T3", "T4"])
    ap.add_argument("--k", type=int, default=1)
    ap.add_argument("--n", type=int, default=1)
    ap.add_argument("--mode", default="decompose", choices=["decompose", "redundant"])
    ap.add_argument("--context", default="shared", choices=["shared", "partition"])
    ap.add_argument("--unmatched", action="store_true", help="T2/T3: every branch/iteration gets the full budget")
    ap.add_argument("--layout", default="P3", choices=["P0", "P2", "P3"])
    ap.add_argument("--tasks", default="synthetic", choices=["synthetic", "real"])
    ap.add_argument("--domain", default=None)
    ap.add_argument("--per-domain", type=int, default=0, help="real tasks: first N per domain (overrides --n-wf)")
    ap.add_argument("--n-wf", type=int, default=10)
    ap.add_argument("--doc-words", type=int, default=1200)
    ap.add_argument("--out", default=None, help="P,E,V workflow-total output tokens (fixed length); omit = natural")
    ap.add_argument("--exec-temp", type=float, default=0.0)
    ap.add_argument("--warm", action="store_true", help="do not reset the prefix cache before each workflow")
    ap.add_argument("--gap", type=float, default=1.0, help="idle seconds between workflows")
    ap.add_argument("--gpu-ms", type=int, default=100)
    ap.add_argument("--poll-s", type=float, default=0.25)
    ap.add_argument("--no-samplers", action="store_true", help="GPU sampler and /metrics poller off (overhead check)")
    ap.add_argument("--mock", action="store_true")
    a = ap.parse_args()

    out_tok = tuple(int(x) for x in a.out.split(",")) if a.out else None
    spec = Spec(a.topology, a.k, a.n, a.mode, a.context, not a.unmatched, out_tok)
    out = ROOT / "results/e1_6" / ("_mock" if a.mock else f"raw/{a.stage}") / a.name
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} exists and is not empty")
    url = None if a.mock else base_url_from_env()
    client = MockClient() if a.mock else VLLMClient(url)
    ctx = Ctx(client, out, a.layout, a.seed, a.exec_temp)
    tasks = tasks_for(a)
    meta = {"name": a.name, "stage": a.stage, "args": vars(a), "spec": spec.__dict__, "label": spec.label(),
            "task_ids": [t["task_id"] for t in tasks], "sampling_pins": SAMPLING_PINS,
            "templates_sha256": hashlib.sha256(json.dumps(template_registry()).encode()).hexdigest(),
            "git": os.environ.get("E1_GIT") or subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"],
                                                               capture_output=True, text=True, check=False).stdout.strip(),
            "client_host": "gpu-node-1 (localhost)" if os.environ.get("E1_NODE_LOCAL") == "1" else "local",
            "mock": a.mock}
    off = a.mock or a.no_samplers
    sampler = None if off else GpuSampler(out / "gpu.csv", period_ms=a.gpu_ms)
    poller = None if off else MetricsPoller(VLLMClient(url), out / "metrics_ts.jsonl", period_s=a.poll_s)
    for s in (sampler, poller):
        if s:
            s.start()
    m0, t0 = snapshot(client), time.time()
    resets = []
    reset = None if a.warm else (lambda: resets.append(client.reset_prefix_cache()))
    wfs = run_sequence(ctx, spec, tasks, reset, a.gap, {"run": a.name, "seed": a.seed})
    t1, m1 = time.time(), snapshot(client)
    for s in (poller, sampler):
        if s:
            s.stop()
    meta["cache_config_info"] = next((x for x in client.metrics_text().splitlines()
                                      if x.startswith("vllm:cache_config_info{")), "")
    (out / "metrics_delta.json").write_text(json.dumps({"before": m0, "after": m1, "delta": delta(m0, m1)}, indent=1))
    bad = [w["workflow_id"] for w in wfs if w["status"] != "ok"]
    meta |= {"start_et": datetime.fromtimestamp(t0, ET).isoformat(timespec="seconds"),
             "end_et": datetime.fromtimestamp(t1, ET).isoformat(timespec="seconds"), "t0": t0, "t1": t1,
             "wall_s": round(t1 - t0, 2), "utc_end": datetime.now(UTC).isoformat(timespec="seconds"),
             "n_workflows": len(wfs), "failed_workflows": bad, "reset_status": sorted(set(map(str, resets)))}
    (out / "meta.json").write_text(json.dumps(meta, indent=1, sort_keys=True, default=str))
    med = sorted(w["wall_s"] for w in wfs)[len(wfs) // 2]
    print(json.dumps({"name": a.name, "label": spec.label(), "n": len(wfs), "failed": len(bad),
                      "median_wall_s": round(med, 3), "wall_s": meta["wall_s"]}))
    if bad:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
