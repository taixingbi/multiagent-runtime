"""Generate the frozen E1.6 manifests (configs/e1_6/*.json + manifest_index.json). Deterministic.

Each manifest: {"block", "stage", "server", "runs": [{"name", **e16_run args}]}. Later manifests are added only
after the block they depend on (B00 -> B01_cal -> B01_orc -> B01), with values taken from frozen analysis tables
(results/e1_6/tables/*.json); once frozen, a manifest is never edited (a change means a new manifest name).
Seeds by purpose (workload_definitions.md section 7): calibration 801-802, oracle 821, confirm 831-833,
isolated 861-862. Open-loop runs of one seed share the trace on purpose (matched across controllers).

  uv run python scripts/e16_make_manifests.py
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "configs/e1_6"

ISO_SHAPES = ["W0", "IN-S", "IN-L", "OUT-M", "OUT-L", "EQ-P", "EQ-D", "OUT-U", "SH-50", "SH-90", "NR", "SHORT"]
ISO_SEEDS = (861, 862)
LAMBDA0_GRID = (0.8, 1.0, 1.1, 1.2, 1.3, 1.4)  # E16-D07: brackets W0's measured knee (WL-C closed loop 1.37 wf/s)
CAL_SEEDS = (801, 802)


def r(name: str, **kw) -> dict:
    return {"name": name, **kw}


def ol(name, stage, seed, shape, rate, policy, obs, args=None, burst=None, duration=240) -> dict:
    run = r(name, stage=stage, seed=seed, shape=shape, rate=rate, duration=duration, drain_cap=120, policy=policy,
            obs=obs, kv_events=True)
    if args:
        run["policy_args"] = args
    if burst:
        run["burst"] = burst
    return run


def b00() -> dict:
    """Isolated baselines (SLOs, volume accounting, generator checks) and the W0 rate pilot (E16-D07)."""
    runs = []
    for seed in ISO_SEEDS:
        for sh in ISO_SHAPES:
            runs.append(r(f"B00_iso_{sh}_s{seed}", stage="pilot", seed=seed, shape=sh,
                          iso=20 if sh == "OUT-U" else 10, kv_events=True))
    for lam in LAMBDA0_GRID:
        for pol, args in (("native", None), ("fixed", {"limit": 16})):
            runs.append(ol(f"B00_rate_W0_{lam}_{pol}_s{CAL_SEEDS[0]}", "pilot", CAL_SEEDS[0], "W0", lam, pol, "black",
                           args))
    return {"block": "B00", "stage": "pilot", "server": "S-obs", "runs": runs,
            "note": "frozen at P1 start (E16-D07): isolated x 12 shapes x 2 seeds; lambda0 pilot native vs fixed L=16"}


def manifests() -> dict[str, dict]:
    return {"B00": b00()}


ORDER = ["B00"]


def dump(man: dict) -> str:
    return json.dumps(man, indent=1, sort_keys=True) + "\n"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    ms = manifests()
    assert set(ms) == set(ORDER)
    idx_p = OUT / "manifest_index.json"
    idx = json.loads(idx_p.read_text()) if idx_p.exists() else {"order": [], "files": {}}
    names = [x["name"] for k in ORDER for x in ms[k]["runs"]]
    assert len(names) == len(set(names)), "duplicate run names"
    for k in ORDER:
        body = dump(ms[k])
        f = OUT / f"{k}.json"
        sha = hashlib.sha256(body.encode()).hexdigest()
        if f"{k}.json" in idx["files"] and idx["files"][f"{k}.json"]["sha256"] != sha:
            raise SystemExit(f"{k} is frozen with a different sha256; add a new manifest instead of editing it")
        f.write_text(body)
        idx["files"][f"{k}.json"] = {"sha256": sha, "runs": len(ms[k]["runs"]), "server": ms[k]["server"],
                                     "stage": ms[k]["stage"]}
    idx["order"] = ORDER
    idx_p.write_text(json.dumps(idx, indent=1, sort_keys=True) + "\n")
    print(json.dumps({k: v["runs"] for k, v in idx["files"].items()}))


if __name__ == "__main__":
    main()
