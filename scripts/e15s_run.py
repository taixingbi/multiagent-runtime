"""One E1.5s run (docs/e1_5s/experimental_protocol.md).

  open loop : e15s_run.py --stage confirm --name X --seed 831 --shape W0 --rate 0.9 --duration 240 [--burst '[60,9,5]']
              --policy token_budget --policy-args '{"budget": 30000}' --obs app [--drain-cap 120]
  phased    : e15s_run.py ... --schedule '[{"t0":0,"t1":180,"shape":"W0","rate":0.9}, ...]'
  isolated  : e15s_run.py --stage pilot --name X --seed 861 --shape OUT-U --iso 20
  common    : --kv-events, --no-reset, --mock

Writes results/e1_5s/raw/<stage>/<name>/ (mock: results/e1_5s/_mock/<name>/): trace.jsonl, request_ledger.jsonl,
request_manifest.jsonl, workflows.jsonl, sched_trace.jsonl, metrics_ts.jsonl, metrics_delta.json, gpu.csv,
kv_events.jsonl, meta.json.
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
from e1.client import SAMPLING_PINS, VLLMClient
from e1.prompts import template_registry
from e1.telemetry import GpuSampler, MetricsPoller, base_url_from_env, delta, snapshot
from e15.client import GuardedClient, MockStreamClient, StreamClient
from e15s import workload as W
from e15s.driver import RunCfg, isolated, open_loop
from e15s.policies import MODES, ServerView, has_engine, make_policy

ET = ZoneInfo("America/New_York")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True, choices=["pilot", "confirm", "diag", "dev"])
    ap.add_argument("--name", required=True)
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--shape", default=None, choices=list(W.SHAPES))
    ap.add_argument("--rate", type=float, default=None)
    ap.add_argument("--duration", type=float, default=240)
    ap.add_argument("--burst", default=None, help="JSON [cycle_s, on_s, k]")
    ap.add_argument("--schedule", default=None, help="JSON list of segments (overrides --shape/--rate)")
    ap.add_argument("--iso", type=int, default=0, help="isolated: run this many workflows back to back (c = 1)")
    ap.add_argument("--drain-cap", type=float, default=120)
    ap.add_argument("--policy", default="native")
    ap.add_argument("--policy-args", default="{}")
    ap.add_argument("--obs", default="black", choices=MODES)
    ap.add_argument("--kv-events", action="store_true")
    ap.add_argument("--no-reset", action="store_true")
    ap.add_argument("--mock", action="store_true")
    a = ap.parse_args()

    out = ROOT / "results/e1_5s" / ("_mock" if a.mock else f"raw/{a.stage}") / a.name
    if (out / "meta.json").exists():
        sys.exit(f"{out} already complete; refusing to overwrite")
    out.mkdir(parents=True, exist_ok=True)
    if a.schedule:
        sched = json.loads(a.schedule)
    elif a.iso:
        sched = W.stationary(a.shape, 1.0, 100 * a.iso)  # only the per-workflow draws matter (no arrival times)
    else:
        sched = W.stationary(a.shape, a.rate, a.duration, json.loads(a.burst) if a.burst else None)
    tr = W.trace(sched, a.seed)
    if a.iso:
        tr = tr[: a.iso]
        assert len(tr) == a.iso, "isolated trace too short"
    with (out / "trace.jsonl").open("w") as f:
        f.writelines(json.dumps(x, sort_keys=True) + "\n" for x in tr)

    url = None if a.mock else base_url_from_env()
    raw_client = MockStreamClient(sleep_scale=0.0) if a.mock else StreamClient(url)
    req_client = raw_client if has_engine(a.obs) else GuardedClient(raw_client)
    ctl = raw_client if a.mock else VLLMClient(url)  # measurement/control connection, never given to a controller
    meta = {"name": a.name, "stage": a.stage, "args": vars(a), "schedule": sched, "trace_sha": W.trace_sha(tr),
            "shapes": W.shapes_table(), "sampling_pins": SAMPLING_PINS,
            "templates_sha256": hashlib.sha256(json.dumps(template_registry()).encode()).hexdigest(),
            "git": os.environ.get("E1_GIT") or subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"],
                                                               capture_output=True, text=True, check=False).stdout.strip(),
            "client_host": "gpu-node-1 (localhost)" if os.environ.get("E1_NODE_LOCAL") == "1" else "local",
            "mock": a.mock}
    sub = None
    if a.kv_events and not a.mock:
        from e15.kv_events import KVEventSubscriber

        sub = KVEventSubscriber(out / "kv_events.jsonl")
        sub.start()
    if not a.no_reset:
        meta["reset_status"] = ctl.reset_prefix_cache()
    sampler = None if a.mock else GpuSampler(out / "gpu.csv")
    poller = None if a.mock else MetricsPoller(VLLMClient(url), out / "metrics_ts.jsonl")
    for s in (sampler, poller):
        if s:
            s.start()
    cfg = RunCfg(req_client, out, a.name, a.seed, a.obs)
    m0, t0 = snapshot(ctl), time.time()
    if a.iso:
        summ = isolated(cfg, tr)
    else:
        pol = make_policy(a.policy, a.obs, json.loads(a.policy_args))
        sv = (ServerView(raw_client if a.mock else VLLMClient(url))) if has_engine(a.obs) else None
        summ = open_loop(cfg, tr, pol, a.drain_cap, sv)
    t1, m1 = time.time(), snapshot(ctl)
    for s in (poller, sampler):
        if s:
            s.stop()
    if sub:
        meta["kv_events"] = sub.stop()
        t_tok = time.time()
        with (out / "tokens.jsonl").open("w") as f:
            for line in (out / "request_manifest.jsonl").read_text().splitlines():
                m = json.loads(line)
                f.write(json.dumps({"request_id": m["request_id"], "tokens": ctl.tokenize(m["messages"])}) + "\n")
        meta["tokenize_s"] = round(time.time() - t_tok, 2)
    meta["cache_config_info"] = next((x for x in ctl.metrics_text().splitlines()
                                      if x.startswith("vllm:cache_config_info{")), "")
    (out / "metrics_delta.json").write_text(json.dumps({"before": m0, "after": m1, "delta": delta(m0, m1)}, indent=1))
    meta |= {"start_et": datetime.fromtimestamp(t0, ET).isoformat(timespec="seconds"),
             "end_et": datetime.fromtimestamp(t1, ET).isoformat(timespec="seconds"), "t0": t0, "t1": t1,
             "wall_s": round(t1 - t0, 2), "utc_end": datetime.now(UTC).isoformat(timespec="seconds"), "summary": summ}
    (out / "meta.json").write_text(json.dumps(meta, indent=1, sort_keys=True, default=str))
    print(json.dumps({"name": a.name, "wall_s": meta["wall_s"], "trace_sha": meta["trace_sha"],
                      **{k: summ[k] for k in ("offered", "incomplete_pending", "max_arrival_lag_s") if k in summ}}))


if __name__ == "__main__":
    main()
