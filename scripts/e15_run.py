"""One E1.5 run (protocol: docs/e1_5/protocol.md).

  closed loop : e15_run.py --stage pilot --name X --workload WL-A --loop closed --concurrency 24 [--n 72]
                [--stagger 2] [--short-slots 8] [--gap 0] [--doc-words 2400] [--out-tokens 64] --seed 1
  open loop   : e15_run.py ... --loop open --rate 0.6 --duration 240 --drain-cap 120 --policy fixed
                --policy-args '{"limit": 16}' --obs white|black|app [--short-frac 0.5] [--profile file.json]
  common      : --kv-events (subscribe to the server's KV events), --mock, --layout P2

Writes results/e1_5/raw/<stage>/<name>/ (mock: results/e1_5/_mock/<name>/):
  request_ledger.jsonl, request_manifest.jsonl, workflows.jsonl, sched_trace.jsonl, metrics_ts.jsonl,
  metrics_delta.json, gpu.csv, kv_events.jsonl, meta.json. Real runs are appended to results/e1_5/run_index.jsonl.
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
from e15.driver import RunCfg, TaskFactory, closed_loop, open_loop
from e15.policies import ServerView, make_policy

ET = ZoneInfo("America/New_York")
WORDS = {"WL-A": 2400, "WL-B": 2400, "WL-C": 1200, "WL-M": 2400, "WL-I": 2400}
LAYOUT = {"WL-A": "P2", "WL-B": "P3", "WL-C": "P2", "WL-M": "P2", "WL-I": "P2"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True, choices=["pilot", "confirm", "diag"])
    ap.add_argument("--name", required=True)
    ap.add_argument("--workload", required=True, choices=list(WORDS))
    ap.add_argument("--loop", default="closed", choices=["closed", "open"])
    ap.add_argument("--concurrency", type=int, default=16)
    ap.add_argument("--n", type=int, default=None, help="closed loop: workflows (default max(48, 3c))")
    ap.add_argument("--stagger", type=float, default=2.0)
    ap.add_argument("--short-slots", type=int, default=0)
    ap.add_argument("--short-words", type=int, default=300)
    ap.add_argument("--rate", type=float, default=0.5)
    ap.add_argument("--duration", type=float, default=240)
    ap.add_argument("--drain-cap", type=float, default=120)
    ap.add_argument("--short-frac", type=float, default=0.0)
    ap.add_argument("--policy", default="native")
    ap.add_argument("--policy-args", default="{}")
    ap.add_argument("--obs", default="white", choices=["white", "black", "app"])
    ap.add_argument("--profile", default=None)
    ap.add_argument("--gap", type=float, default=0.0)
    ap.add_argument("--doc-words", type=int, default=None)
    ap.add_argument("--out-tokens", type=int, default=64)
    ap.add_argument("--layout", default=None)
    ap.add_argument("--shared-fraction", type=float, default=0.5)
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--kv-events", action="store_true")
    ap.add_argument("--no-reset", action="store_true")
    ap.add_argument("--mock", action="store_true")
    a = ap.parse_args()

    out = ROOT / "results/e1_5" / ("_mock" if a.mock else f"raw/{a.stage}") / a.name
    if (out / "meta.json").exists():
        sys.exit(f"{out} already complete; refusing to overwrite")
    out.mkdir(parents=True, exist_ok=True)
    words = a.doc_words or WORDS[a.workload]
    layout = a.layout or LAYOUT[a.workload]
    n = a.n or max(48, 3 * a.concurrency)
    url = None if a.mock else base_url_from_env()
    raw_client = MockStreamClient(sleep_scale=0.0) if a.mock else StreamClient(url)
    req_client = GuardedClient(raw_client) if a.obs in ("black", "app") else raw_client
    # control/measurement client: separate connection pool, never handed to the scheduler
    ctl = raw_client if a.mock else VLLMClient(url)
    profile = json.loads(Path(a.profile).read_text()) if a.profile else {}
    meta = {"name": a.name, "stage": a.stage, "args": vars(a), "workload": a.workload, "layout": layout,
            "doc_words": words, "n_workflows": n if a.loop == "closed" else None, "sampling_pins": SAMPLING_PINS,
            "templates_sha256": hashlib.sha256(json.dumps(template_registry()).encode()).hexdigest(),
            "git": os.environ.get("E1_GIT") or subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"],
                                                               capture_output=True, text=True, check=False).stdout.strip(),
            "client_host": "gpu-node-1 (localhost)" if os.environ.get("E1_NODE_LOCAL") == "1" else "local",
            "server_args_hint": os.environ.get("E15_SERVER_MODE"), "mock": a.mock}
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
    cfg = RunCfg(req_client, out, a.name, a.workload, layout, a.out_tokens, a.gap, a.seed, a.obs, profile)
    factory = TaskFactory(a.workload, words, a.seed, a.short_words, n_hint=max(n, 2048) if a.workload == "WL-B" else n,
                          shared_fraction=a.shared_fraction)
    m0, t0 = snapshot(ctl), time.time()
    if a.loop == "closed":
        closed_loop(cfg, factory, a.concurrency, n, a.stagger, a.short_slots)
        summ = {}
    else:
        pol = make_policy(a.policy, a.obs, json.loads(a.policy_args))
        sv = ServerView(VLLMClient(url) if not a.mock else raw_client) if a.obs == "white" else None
        summ = open_loop(cfg, factory, pol, a.rate, a.duration, a.drain_cap, a.short_frac, sv)
    t1, m1 = time.time(), snapshot(ctl)
    for s in (poller, sampler):
        if s:
            s.stop()
    if sub:
        meta["kv_events"] = sub.stop()
        # after the measured period: token ids of every request, for the block-hash join (analysis only)
        t_tok = time.time()
        with (out / "tokens.jsonl").open("w") as f:
            for line in (out / "request_manifest.jsonl").read_text().splitlines():
                m = json.loads(line)
                f.write(json.dumps({"request_id": m["request_id"], "tokens": ctl.tokenize(m["messages"])}) + "\n")
        meta["tokenize_s"] = round(time.time() - t_tok, 2)
    cc = next((x for x in ctl.metrics_text().splitlines() if x.startswith("vllm:cache_config_info{")), "")
    meta["cache_config_info"] = cc[:400]
    (out / "metrics_delta.json").write_text(json.dumps({"before": m0, "after": m1, "delta": delta(m0, m1)}, indent=1))
    meta |= {"start_et": datetime.fromtimestamp(t0, ET).isoformat(timespec="seconds"),
             "end_et": datetime.fromtimestamp(t1, ET).isoformat(timespec="seconds"), "t0": t0, "t1": t1,
             "wall_s": round(t1 - t0, 2), "utc_end": datetime.now(UTC).isoformat(timespec="seconds"),
             "open_loop": summ}
    (out / "meta.json").write_text(json.dumps(meta, indent=1, sort_keys=True, default=str))
    if not a.mock:
        with (ROOT / "results/e1_5/run_index.jsonl").open("a") as f:
            f.write(json.dumps({"name": a.name, "stage": a.stage, "wall_s": meta["wall_s"], "end_et": meta["end_et"],
                                "client": meta["client_host"]}) + "\n")
    print(json.dumps({"name": a.name, "wall_s": meta["wall_s"], **({"kv_events": meta.get("kv_events")} if sub else {}),
                      **({k: summ[k] for k in ("offered", "incomplete_pending", "rejected")} if summ else {})}))


if __name__ == "__main__":
    main()
