"""Execute one frozen E1.6 manifest, resumably, on gpu-node-1 against localhost (E-D11).

  uv run python scripts/e16_run_block.py B00 [--mock] [--dry-run] [--only NAME]

* Verifies the manifest's sha256 against configs/e1_6/manifest_index.json.
* Verifies the live server's command matches the manifest's serving mode (src/e15/serving.py), and that no other
  GPU compute process exists; refuses otherwise.
* Skips runs whose meta.json exists (resume); never overwrites. A failed run's partial directory is moved to
  results/e1_6/raw/_failed/<name>_<utc> and the run is retried once; a second failure stops the manifest.
* Code is rsynced to ~/e16topo_runner/ on the node (separate from E1/E1.5/E1.5s runners; T16-D02); each finished run is fetched back.
* Tracking: results/e1_6/block_tracking.jsonl (UTC + ET), results/e1_6/run_index.jsonl, results/e1_6/state.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from e15 import serving

EXP = ROOT / "configs/e1_6"
RES = ROOT / "results/e1_6"
ET = ZoneInfo("America/New_York")
NODE = "gpu-node-1"
REMOTE_ROOT = "e16topo_runner/multiagent-runtime"
REMOTE_PY = "/home/tb/miniconda3/envs/vllm/bin/python"
BOOL = {"mock", "unmatched", "warm", "no_samplers"}


def et_now() -> str:
    return datetime.now(ET).strftime("%Y-%m-%d %H:%M:%S ET")


def load(key: str) -> dict:
    body = (EXP / f"{key}.json").read_bytes()
    want = json.loads((EXP / "manifest_index.json").read_text())["files"][f"{key}.json"]["sha256"]
    if hashlib.sha256(body).hexdigest() != want:
        sys.exit(f"manifest {key} does not match its frozen sha256; refusing")
    return json.loads(body)


def args_of(run: dict) -> list[str]:
    out = []
    for k, v in run.items():
        if k in BOOL:
            if v:
                out.append(f"--{k.replace('_', '-')}")
            continue
        out += [f"--{k.replace('_', '-')}", json.dumps(v) if isinstance(v, (dict, list)) else str(v)]
    return out


def ssh(cmd: str, check: bool = True, capture: bool = True) -> str:
    p = subprocess.run(["ssh", "-o", "BatchMode=yes", NODE, cmd], capture_output=capture, text=True, check=False)
    if check and p.returncode:
        raise RuntimeError(f"ssh failed ({p.returncode}): {cmd[:120]} :: {(p.stderr or '')[:300]}")
    return p.stdout if capture else ""


def live_mode() -> tuple[str | None, int]:
    ps = [x for x in ssh("ps -eo args | grep -E '[p]ython[0-9.]* .*vllm serve' || true").splitlines() if x.strip()]
    gpu = [x for x in ssh("nvidia-smi --query-compute-apps=pid --format=csv,noheader").split() if x.strip()]
    if len(ps) != 1:
        return None, len(gpu)
    a = ps[0]
    return serving.detect(a[a.find("vllm serve") + len("vllm serve"):].split()), len(gpu)


def track(ev: dict) -> None:
    ev = {"utc": datetime.now(UTC).isoformat(timespec="seconds"), "et": et_now(), **ev}
    with (RES / "block_tracking.jsonl").open("a") as f:
        f.write(json.dumps(ev, sort_keys=True) + "\n")


def set_current(cur: dict | None) -> None:
    p = RES / "state.json"
    st = json.loads(p.read_text())
    st["current"] = cur
    st["gpu_held"] = cur is not None
    p.write_text(json.dumps(st, indent=1) + "\n")


def sync(git: str) -> None:
    ssh(f"mkdir -p {REMOTE_ROOT}/results/e1_6/raw")
    subprocess.run(["rsync", "-a", "--delete", "--exclude", "__pycache__", "src", "scripts", "configs",
                    f"{NODE}:{REMOTE_ROOT}/"], cwd=ROOT, check=True)
    # real-task text only (agent-visible); references never leave this machine (e1.evaluate runs locally)
    ssh(f"mkdir -p {REMOTE_ROOT}/data/e1")
    subprocess.run(["rsync", "-a", "data/e1/tasks.jsonl", f"{NODE}:{REMOTE_ROOT}/data/e1/tasks.jsonl"], cwd=ROOT,
                   check=True)


def run_remote(run: dict, stage: str, git: str) -> int:
    args = " ".join(f"'{x}'" for x in args_of(run))
    inner = (f"cd {REMOTE_ROOT} && E1_BASE_URL=http://localhost:8000 E1_NODE_LOCAL=1 E1_GIT={git} "
             f"{REMOTE_PY} scripts/e16_run.py {args}")
    p = subprocess.run(["ssh", "-o", "BatchMode=yes", NODE, inner], text=True, capture_output=True, check=False)
    print((p.stdout or "").strip()[-400:], (p.stderr or "").strip()[-600:] if p.returncode else "")
    return p.returncode


def fetch(run: dict, stage: str) -> None:
    dst = RES / "raw" / stage
    dst.mkdir(parents=True, exist_ok=True)
    subprocess.run(["rsync", "-a", f"{NODE}:{REMOTE_ROOT}/results/e1_6/raw/{stage}/{run['name']}", str(dst)],
                   check=False, capture_output=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("key")
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only", default=None)
    a = ap.parse_args()
    man = load(a.key)
    stage = man["stage"]
    runs = [x for x in man["runs"] if a.only in (None, x["name"])]
    base = RES / ("_mock" if a.mock else f"raw/{stage}")
    pending = [x for x in runs if not (base / x["name"] / "meta.json").exists()]
    print(json.dumps({"manifest": a.key, "server": man["server"], "runs": len(runs), "pending": len(pending)}))
    if a.dry_run:
        for x in pending:
            print("e16_run.py " + " ".join(args_of(x)))
        return
    if a.mock:
        for x in pending:
            subprocess.run([sys.executable, str(ROOT / "scripts/e16_run.py"), *args_of(x), "--mock"], check=True)
        return
    mode, n_gpu = live_mode()
    if mode != man["server"] or n_gpu != 1:
        sys.exit(f"live serving mode {mode} (gpu procs {n_gpu}) != manifest {man['server']}; refusing")
    git = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                         check=False).stdout.strip()
    sync(git)
    track({"event": "manifest_start", "manifest": a.key, "block": man["block"], "server": mode, "pending": len(pending)})
    for x in pending:
        for attempt in (1, 2):
            set_current({"manifest": a.key, "run": x["name"], "attempt": attempt, "since_et": et_now()})
            track({"event": "run_start", "run": x["name"], "attempt": attempt, "block": man["block"]})
            t0 = datetime.now(UTC)
            rc = run_remote(x, stage, git)
            fetch(x, stage)
            wall = (datetime.now(UTC) - t0).total_seconds()
            ok = rc == 0 and (base / x["name"] / "meta.json").exists()
            track({"event": "run_done" if ok else "run_failed", "run": x["name"], "rc": rc, "wall_s": round(wall, 1),
                   "attempt": attempt, "block": man["block"]})
            if ok:
                meta = json.loads((base / x["name"] / "meta.json").read_text())
                with (RES / "run_index.jsonl").open("a") as f:
                    f.write(json.dumps({"name": x["name"], "manifest": a.key, "stage": stage, "server": mode,
                                        "wall_s": meta["wall_s"], "end_et": meta["end_et"],
                                        "client": meta["client_host"]}) + "\n")
                break
            failed = RES / "raw/_failed" / f"{x['name']}_{datetime.now(UTC).strftime('%H%M%S')}"
            failed.parent.mkdir(parents=True, exist_ok=True)
            if (base / x["name"]).exists():
                (base / x["name"]).rename(failed)
            ssh(f"rm -rf {REMOTE_ROOT}/results/e1_6/raw/{stage}/{x['name']}", check=False)
            if attempt == 2:
                set_current(None)
                track({"event": "manifest_stopped", "manifest": a.key, "run": x["name"]})
                sys.exit(f"{x['name']} failed twice; stopping")
    set_current(None)
    track({"event": "manifest_done", "manifest": a.key})


if __name__ == "__main__":
    main()
