"""Execute one frozen E1 experiment manifest, resumably.

  uv run python scripts/run_block.py B05 [--mock] [--dry-run]

* Verifies the manifest's sha256 against configs/e1_experiments/manifest_index.json (frozen manifests only).
* Verifies the live server's prefix-caching mode (vllm:cache_config_info) matches the manifest's "server".
* Skips runs whose output already has meta.json (resume after interruption); never overwrites.
* Real runs execute ON gpu-node-1 against localhost:8000 (E-D11: the Mac-node Wi-Fi link adds up to ~0.8 s of
  jitter to client timings). Code and task data are rsynced to ~/e1_runner/ on the node; each finished run's
  directory is rsynced back. The node's existing Python is used; nothing is installed there.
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


NODE = "gpu-node-1"
REMOTE_ROOT = "e1_runner/multiagent-runtime"  # under the node user's home; code + data only, no installs
REMOTE_PY = "/home/tb/miniconda3/envs/vllm/bin/python"  # existing interpreter (httpx, numpy); never modified


def sync_code() -> None:
    """Copy code, configs and task data to the node (E-D11). Results never flow this way."""
    subprocess.run(["ssh", "-o", "BatchMode=yes", NODE, f"mkdir -p {REMOTE_ROOT}/results/e1/raw"], check=True)
    subprocess.run(["rsync", "-a", "--delete", "--exclude", "__pycache__", "src", "scripts", "configs", "data",
                    f"{NODE}:{REMOTE_ROOT}/"], cwd=ROOT, check=True)


def remote_cmd(cmd: list[str], git: str) -> list[str]:
    """Run a script on the node against localhost:8000 so client timings exclude the Mac-node network."""
    args = " ".join(f"'{x}'" for x in cmd[2:])
    inner = (f"cd {REMOTE_ROOT} && E1_BASE_URL=http://localhost:8000 E1_NODE_LOCAL=1 E1_GIT={git} "
             f"{REMOTE_PY} scripts/{Path(cmd[1]).name} {args}")
    return ["ssh", "-o", "BatchMode=yes", NODE, inner]


def fetch(run: dict) -> None:
    subprocess.run(["rsync", "-a", f"{NODE}:{REMOTE_ROOT}/results/e1/raw/{run['name']}", str(ROOT / "results/e1/raw/")],
                   check=False, capture_output=True)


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
    git = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                         check=False).stdout.strip()
    if not a.mock:
        sync_code()
    track({"block": man["block"], "manifest": a.key, "event": "manifest_start", "pending": len(pending),
           "client": "mock" if a.mock else "gpu-node-1 localhost"}, a.mock)
    for i, r in enumerate(pending, 1):
        set_current({"manifest": a.key, "run": r["name"], "started_et": et_now(), "index": i,
                     "pending": len(pending)}, a.mock)
        t0 = time.time()
        env = os.environ | {"E1_MOCK_APC": "1" if man["server"] == "apc" else "0"}
        for attempt in (1, 2):  # one bounded retry of a failed run; partial output is kept for audit
            cmd = argv(r, a.mock) if a.mock else remote_cmd(argv(r, False), git)
            p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=False, env=env)
            if not a.mock:
                fetch(r)
                if p.returncode != 0:  # clear the node-side partial so the retry starts clean
                    subprocess.run(["ssh", "-o", "BatchMode=yes", NODE,
                                    f"rm -rf {REMOTE_ROOT}/results/e1/raw/{r['name']}"], check=False)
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
        meta_p = done_path(r, a.mock).parent / "meta.json"
        if ok and not a.mock and meta_p.exists():  # index lives on the Mac; the node copy is discarded
            m = json.loads(meta_p.read_text())
            with (ROOT / "results/e1/run_index.jsonl").open("a") as f:
                f.write(json.dumps({"name": r["name"], "wall_s": m.get("wall_s"), "end_et": m.get("end_et"),
                                    "n_tasks": m.get("n_tasks"), "client": m.get("client_host")}) + "\n")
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
