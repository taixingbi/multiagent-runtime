"""Execute one frozen E1 experiment manifest, resumably.

  uv run python scripts/run_block.py B05 [--mock] [--dry-run]

* Verifies the manifest's sha256 against configs/e1_experiments/manifest_index.json (frozen manifests only).
* Verifies the live server's prefix-caching mode (vllm:cache_config_info) matches the manifest's "server".
* Skips runs whose output already has meta.json (resume after interruption); never overwrites.
* Persists progress to results/e1/state.json ("current") and results/e1/block_tracking.jsonl before/after runs.
Mock runs go to results/e1/raw/_mock/ and touch neither state.json nor block_tracking.jsonl.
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
EXP = ROOT / "configs/e1_experiments"
ET = ZoneInfo("America/New_York")
FLAGS = {"reset", "warm", "mock"}


def et_now() -> str:
    return datetime.now(ET).strftime("%Y-%m-%d %H:%M:%S ET")


def load_manifest(key: str) -> dict:
    body = (EXP / f"{key}.json").read_bytes()
    idx = json.loads((EXP / "manifest_index.json").read_text())
    want = idx["files"][f"{key}.json"]["sha256"]
    got = hashlib.sha256(body).hexdigest()
    if got != want:
        sys.exit(f"manifest {key} sha256 {got[:12]} != frozen {want[:12]}; refusing")
    return json.loads(body)


def argv(run: dict, mock: bool) -> list[str]:
    script = run["script"]
    out = [sys.executable, str(ROOT / "scripts" / script)]
    for k, v in run.items():
        if k in ("name", "script") and script == "microbench.py":
            continue
        if k == "script":
            continue
        if k in FLAGS:
            if v:
                out.append(f"--{k}")
            continue
        out += [f"--{k.replace('_', '-')}", str(v)]
    if mock:
        out.append("--mock")
    return out


def done_path(run: dict, mock: bool) -> Path:
    base = ROOT / "results/e1/raw" / ("_mock" if mock else "")
    if run["script"] == "microbench.py":
        return base / run["name"] / "micro.jsonl"
    return base / run["name"] / "meta.json"


def server_mode(mock: bool) -> str | None:
    if mock:
        return None
    from e1.client import VLLMClient
    from e1.telemetry import base_url_from_env

    c = VLLMClient(base_url_from_env())
    try:
        for line in c.metrics_text().splitlines():
            if line.startswith("vllm:cache_config_info{"):
                return "apc" if 'enable_prefix_caching="True"' in line else "noapc"
    finally:
        c.close()
    return "unknown"


def track(ev: dict, mock: bool) -> None:
    if mock:
        return
    ev = {"utc": datetime.now(UTC).isoformat(timespec="seconds"), "et": et_now(), **ev}
    with (ROOT / "results/e1/block_tracking.jsonl").open("a") as f:
        f.write(json.dumps(ev, sort_keys=True) + "\n")


def set_current(cur: dict | None, mock: bool) -> None:
    if mock:
        return
    p = ROOT / "results/e1/state.json"
    st = json.loads(p.read_text())
    st["current"] = cur
    p.write_text(json.dumps(st, indent=1) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("key")
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    man = load_manifest(a.key)
    mode = server_mode(a.mock or a.dry_run)
    if mode is not None and mode != man["server"]:
        sys.exit(f"server prefix caching is {mode}, manifest {a.key} needs {man['server']}; refusing")
    runs = man["runs"]
    pending = [r for r in runs if not done_path(r, a.mock).exists()]
    print(json.dumps({"manifest": a.key, "runs": len(runs), "pending": len(pending), "server": man["server"]}))
    if a.dry_run:
        for r in pending:
            print(" ".join(argv(r, a.mock)[1:]))
        return
    track({"block": man["block"], "manifest": a.key, "event": "manifest_start", "pending": len(pending)}, a.mock)
    for i, r in enumerate(pending, 1):
        set_current({"manifest": a.key, "run": r["name"], "started_et": et_now(), "index": i,
                     "pending": len(pending)}, a.mock)
        t0 = time.time()
        env = os.environ | {"E1_MOCK_APC": "1" if man["server"] == "apc" else "0"}
        for attempt in (1, 2):  # one bounded retry of a failed run; partial output is kept for audit
            p = subprocess.run(argv(r, a.mock), cwd=ROOT, capture_output=True, text=True, check=False, env=env)
            ok = p.returncode == 0 and done_path(r, a.mock).exists()
            if ok or attempt == 2:
                break
            part = done_path(r, a.mock).parent
            dest = part.parent / "_failed" / f"{r['name']}_{int(time.time())}"
            if part.exists():
                dest.parent.mkdir(parents=True, exist_ok=True)
                part.rename(dest)
                (dest / "stderr_tail.txt").write_text(p.stderr[-4000:])
            track({"block": man["block"], "run": r["name"], "event": "run_retry", "rc": p.returncode,
                   "partial_moved_to": str(dest.relative_to(ROOT))}, a.mock)
            print(f"[{et_now()}] retrying {r['name']} (rc={p.returncode})", flush=True)
            time.sleep(5)
        dt = round(time.time() - t0, 1)
        track({"block": man["block"], "run": r["name"], "event": "run_done" if ok else "run_failed", "wall_s": dt,
               "rc": p.returncode}, a.mock)
        print(f"[{et_now()}] {i}/{len(pending)} {r['name']} {'ok' if ok else 'FAILED'} {dt}s", flush=True)
        if not ok:
            print(p.stderr[-2000:], file=sys.stderr)
            set_current({"manifest": a.key, "failed_run": r["name"], "at_et": et_now()}, a.mock)
            sys.exit(2)
    set_current(None, a.mock)
    track({"block": man["block"], "manifest": a.key, "event": "manifest_done"}, a.mock)


if __name__ == "__main__":
    main()
