"""E2 block driver (runs on the Mac). Syncs code to gpu-node-1 (~/e2_runner), runs GPU 2's nvidia-smi sampler on
gpu-node-2 for the block, executes the block's runs on node-1 one after another, and copies results back.

  python scripts/e2_drive.py manifest                 # write configs/e2/manifest.json (frozen run list)
  python scripts/e2_drive.py v01 --name V01           # validation
  python scripts/e2_drive.py block M1 [--cap-s 10800] # one block of the frozen manifest

Rules: a run that exits non-zero is moved to raw/main/_failed/<name>_<ts>/ and rerun once; a second failure stops
the block. Cumulative benchmark wall (V01 + blocks) is tracked in results/e2/progress.jsonl; a run is not started
if the budget cap would be exceeded by its predicted wall.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from e2.cells import BLOCKS, CELLS

ET = ZoneInfo("America/New_York")
N1, N2 = "gpu-node-1", "gpu-node-2"
PY = "/home/tb/miniconda3/envs/vllm/bin/python"
PROG = ROOT / "results/e2/progress.jsonl"
MAN = ROOT / "configs/e2/manifest.json"
Q = "timestamp,utilization.gpu,memory.used,power.draw,temperature.gpu,clocks.sm"


def now() -> str:
    return datetime.now(ET).isoformat(timespec="seconds")


def sh(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=False, text=True, **kw)


def track(**kw) -> None:
    PROG.parent.mkdir(parents=True, exist_ok=True)
    with PROG.open("a") as f:
        f.write(json.dumps({"t_et": now(), **kw}) + "\n")


def spent_s() -> float:
    if not PROG.exists():
        return 0.0
    return sum(r.get("wall_s", 0) for r in map(json.loads, PROG.read_text().splitlines()) if r.get("event") == "run_end")


def sync() -> str:
    git = sh(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], capture_output=True).stdout.strip()
    sh(["ssh", N1, "mkdir -p ~/e2_runner"])
    r = sh(["rsync", "-a", "--exclude", "__pycache__", "src", "scripts", "data", f"{N1}:~/e2_runner/"], cwd=ROOT)
    assert r.returncode == 0, "rsync to node-1 failed"
    return git


def manifest() -> None:
    pred = {(r["cell"], r["placement"]): r["pred_wall_s"]
            for r in json.loads((ROOT / "results/e2/planning/budget_model.json").read_text())["rows"]}
    runs = []
    for b in BLOCKS:
        for c in [x for x in CELLS if x.block == b]:
            est = sum(pred.get((c.name, p), 10.0) + 0.6 for p in c.placements)
            if c.natural:
                for i, (lo, hi) in enumerate(((0, 12), (12, 24))):
                    runs.append({"block": b, "cell": c.name, "seed": 0, "task_range": f"{lo}:{hi}",
                                 "name": f"{b}_{c.name}_{'ab'[i]}", "pred_s": round(est * (hi - lo), 1)})
            else:
                for s in c.seeds:
                    runs.append({"block": b, "cell": c.name, "seed": s, "name": f"{b}_{c.name}_s{s}",
                                 "pred_s": round(est * c.n_tasks, 1)})
    specs = {c.name: c.__dict__ for c in CELLS}
    body = {"runs": runs, "cells": specs,
            "cells_sha256": hashlib.sha256(json.dumps(specs, sort_keys=True, default=str).encode()).hexdigest()}
    MAN.parent.mkdir(parents=True, exist_ok=True)
    MAN.write_text(json.dumps(body, indent=1, default=str))
    print(len(runs), "runs; predicted", round(sum(r["pred_s"] for r in runs)), "s")


def gpu2(start: bool, tag: str) -> None:
    if start:
        cmd = (f"nohup nvidia-smi --query-gpu={Q} --format=csv,noheader,nounits -lms 100 "
               f"> ~/e2_gpu2_{tag}.csv 2>/dev/null < /dev/null & echo $! > ~/e2_gpu2.pid")
        sh(["ssh", "-n", N2, cmd])
    else:
        sh(["ssh", N2, "kill $(cat ~/e2_gpu2.pid) 2>/dev/null; rm -f ~/e2_gpu2.pid"])
        d = ROOT / "results/e2/raw/_gpu2"
        d.mkdir(parents=True, exist_ok=True)
        sh(["scp", "-q", f"{N2}:~/e2_gpu2_{tag}.csv", str(d / f"{tag}.csv")])


def pull(stage: str) -> None:
    (ROOT / f"results/e2/raw/{stage}").mkdir(parents=True, exist_ok=True)
    sh(["rsync", "-a", f"{N1}:~/e2_runner/results/e2/raw/{stage}/", str(ROOT / f"results/e2/raw/{stage}/")])


def remote(args: str, git: str, log: Path) -> int:
    cmd = f"cd ~/e2_runner && E1_NODE_LOCAL=1 E1_GIT={git} {PY} {args}"
    with log.open("a") as f:
        return sh(["ssh", N1, cmd], stdout=f, stderr=subprocess.STDOUT).returncode


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["manifest", "v01", "block"])
    ap.add_argument("block", nargs="?")
    ap.add_argument("--name", default="V01")
    ap.add_argument("--cap-s", type=float, default=10800)
    a = ap.parse_args()
    if a.what == "manifest":
        return manifest()
    git = sync()
    logd = ROOT / "results/e2/logs"
    logd.mkdir(parents=True, exist_ok=True)
    if a.what == "v01":
        tag = a.name
        gpu2(True, tag)
        t0 = time.time()
        track(event="run_start", run=a.name, block="V01")
        rc = remote(f"scripts/e2_v01.py --name {a.name}", git, logd / f"{a.name}.log")
        track(event="run_end", run=a.name, block="V01", rc=rc, wall_s=round(time.time() - t0, 1))
        gpu2(False, tag)
        pull("val")
        sys.exit(rc)
    man = json.loads(MAN.read_text())
    runs = [r for r in man["runs"] if r["block"] == a.block]
    done = {r["run"] for r in map(json.loads, PROG.read_text().splitlines())
            if r.get("event") == "run_end" and r.get("rc") == 0} if PROG.exists() else set()
    gpu2(True, a.block)
    track(event="block_start", block=a.block, git=git)
    try:
        for r in runs:
            if r["name"] in done:
                continue
            if spent_s() + r["pred_s"] > a.cap_s:
                track(event="run_dropped_budget", run=r["name"], block=a.block, spent_s=spent_s())
                continue
            args = f"scripts/e2_run.py --stage main --cell {r['cell']} --seed {r['seed']} --name {r['name']}"
            if r.get("task_range"):
                args += f" --task-range {r['task_range']}"
            for attempt in (1, 2):
                t0 = time.time()
                track(event="run_start", run=r["name"], block=a.block, attempt=attempt)
                rc = remote(args, git, logd / f"{a.block}.log")
                track(event="run_end", run=r["name"], block=a.block, attempt=attempt, rc=rc,
                      wall_s=round(time.time() - t0, 1))
                if rc == 0:
                    break
                ts = datetime.now(ET).strftime("%H%M%S")
                mv = (f"mkdir -p ~/e2_runner/results/e2/raw/main/_failed && mv ~/e2_runner/results/e2/raw/"
                      f"main/{r['name']} ~/e2_runner/results/e2/raw/main/_failed/{r['name']}_{ts}")
                sh(["ssh", N1, mv])
            else:
                track(event="block_stopped", block=a.block, run=r["name"])
                raise SystemExit(f"{r['name']} failed twice")
    finally:
        gpu2(False, a.block)
        pull("main")
        track(event="block_end", block=a.block, spent_s=round(spent_s(), 1))


if __name__ == "__main__":
    main()
