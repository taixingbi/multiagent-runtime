"""Generate the frozen E1.5s manifests (configs/e1_5s/*.json + manifest_index.json). Deterministic.

Each manifest: {"block", "stage", "server", "runs": [{"name", **e15s_run args}]}. Later manifests are added only
after the block they depend on (B00 -> B01_cal -> B01_orc -> B01), with values taken from frozen analysis tables
(results/e1_5s/tables/*.json); once frozen, a manifest is never edited (a change means a new manifest name).
Seeds by purpose (workload_definitions.md section 7): calibration 801-802, oracle 821, confirm 831-833,
isolated 861-862. Open-loop runs of one seed share the trace on purpose (matched across controllers).

  uv run python scripts/e15s_make_manifests.py
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "configs/e1_5s"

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


TAB = ROOT / "results/e1_5s/tables"
L_GRID = (8, 10, 12, 14, 16, 20)
B_MULT = (6, 8, 10, 12, 14, 16, 20, 24)  # x F(W0)
AIMD_GRID = (1000, 2000, 4000)
ORC_MULT = (0.5, 0.75, 1.0, 1.5)  # x the frozen C2 budget
ORC_SEED = 821
CONF_SEEDS = (831, 832, 833)
# stationary evaluation workloads (workload_definitions.md section 4): id -> (shape, rate rule, burst)
WORKLOADS = {
    "W0": ("W0", "l0", None), "IN-S": ("IN-S", "match", None), "IN-L": ("IN-L", "match", None),
    "OUT-M": ("OUT-M", "match", None), "OUT-L": ("OUT-L", "match", None), "EQ-P": ("EQ-P", "match", None),
    "EQ-D": ("EQ-D", "match", None), "OUT-U": ("OUT-U", "match", None), "SH-50": ("SH-50", "match", None),
    "SH-90": ("SH-90", "match", None), "NR": ("NR", "match", None), "MIX-50": ("MIX-50", "match", None),
    "R-0.6": ("W0", 0.6, None), "R-1.3": ("W0", 1.3, None),
    "B-3": ("W0", "l0", [60, 15, 3]), "B-5": ("W0", "l0", [60, 9, 5]),
}


def tab(name: str) -> dict | None:
    p = TAB / f"{name}.json"
    return json.loads(p.read_text()) if p.exists() else None


def rate_of(wid: str, b00t: dict) -> float:
    shape, rule, _ = WORKLOADS[wid]
    lam0 = b00t["lambda0"]
    if rule == "l0":
        return lam0
    if isinstance(rule, float):
        return round(rule * lam0, 4)
    slo = b00t["slo"]
    v = (0.5 * slo["W0"]["V_total"] + 0.5 * slo["SHORT"]["V_total"]) if shape == "MIX-50" else slo[shape]["V_total"]
    return round(lam0 * slo["W0"]["V_total"] / v, 4)


def tag(wid: str) -> str:
    return wid.replace("-", "").replace(".", "")


def b01_cal(b00t: dict) -> dict:
    """Calibration of C1 (L), C2 (B) and C1b (TTFT target) on W0 at lambda0, seeds 801-802 (controller_design 4)."""
    lam, F = b00t["lambda0"], b00t["F_W0"]
    cands = ([("fixed", f"L{x}", "black", {"limit": x}) for x in L_GRID]
             + [("token_budget", f"B{x}F", "app", {"budget": round(x * F)}) for x in B_MULT]
             + [("aimd", f"T{x}", "black", {"ttft_target_ms": x}) for x in AIMD_GRID])
    runs = []
    for k, seed in enumerate(CAL_SEEDS):
        rot = cands[k * len(cands) // 2:] + cands[: k * len(cands) // 2]  # rotate order per seed
        for pol, lab, obs, args in rot:
            runs.append(ol(f"B01cal_W0_{pol}_{lab}_s{seed}", "pilot", seed, "W0", lam, pol, obs, args))
    return {"block": "B01", "stage": "pilot", "server": "S-obs", "runs": runs,
            "note": f"calibration on W0 at lambda0 = {lam} (b00.json); F(W0) = {round(F)} tokens"}


def b01_orc(b00t: dict, cal: dict) -> dict:
    """Oracle O1 (diagnostic): best of 4 budgets around the frozen C2 budget per non-W0 workload, seed 821."""
    B = cal["best"]["token_budget"]["budget"]
    runs = []
    for wid, (shape, _, burst) in WORKLOADS.items():
        if wid == "W0":
            continue
        for m in ORC_MULT:
            runs.append(ol(f"B01orc_{tag(wid)}_B{m}x_s{ORC_SEED}", "pilot", ORC_SEED, shape, rate_of(wid, b00t),
                           "token_budget", "app", {"budget": round(m * B)}, burst))
    return {"block": "B01_orc", "stage": "pilot", "server": "S-obs", "runs": runs,
            "note": f"oracle selection around frozen C2 budget {B}; diagnostic only"}


def b01(b00t: dict, cal: dict, orc: dict) -> dict:
    """Frozen-budget generalization: C0, C1, C1b, C2 (+ O1 off W0) per workload x seeds 831-833 (matched traces)."""
    best = cal["best"]
    ctrls = [("native", "C0", "black", None), ("fixed", "C1", "black", best["fixed"]),
             ("aimd", "C1b", "black", best["aimd"]), ("token_budget", "C2", "app", best["token_budget"])]
    runs = []
    for k, seed in enumerate(CONF_SEEDS):
        for wid, (shape, _, burst) in WORKLOADS.items():
            cs = list(ctrls) + ([("token_budget", "O1", "app", orc["best"][wid])] if wid != "W0" else [])
            cs = cs[k % len(cs):] + cs[: k % len(cs)]
            for pol, lab, obs, args in cs:
                runs.append(ol(f"B01_{tag(wid)}_{lab}_s{seed}", "confirm", seed, shape, rate_of(wid, b00t), pol, obs,
                               args, burst))
    return {"block": "B01", "stage": "confirm", "server": "S-obs", "runs": runs,
            "note": "frozen after B01_cal and B01_orc; seed-major order, controller order rotated per seed"}


def manifests() -> dict[str, dict]:
    m = {"B00": b00()}
    b00t, cal, orc = tab("b00"), tab("b01_cal"), tab("b01_orc")
    if b00t:
        m["B01_cal"] = b01_cal(b00t)
    if b00t and cal:
        m["B01_orc"] = b01_orc(b00t, cal)
    if b00t and cal and orc:
        m["B01"] = b01(b00t, cal, orc)
    return m


ORDER_ALL = ["B00", "B01_cal", "B01_orc", "B01"]
ORDER = ORDER_ALL  # filtered to existing manifests in main()


def dump(man: dict) -> str:
    return json.dumps(man, indent=1, sort_keys=True) + "\n"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    ms = manifests()
    order = [k for k in ORDER_ALL if k in ms]
    idx_p = OUT / "manifest_index.json"
    idx = json.loads(idx_p.read_text()) if idx_p.exists() else {"order": [], "files": {}}
    names = [x["name"] for k in order for x in ms[k]["runs"]]
    assert len(names) == len(set(names)), "duplicate run names"
    for k in order:
        body = dump(ms[k])
        f = OUT / f"{k}.json"
        sha = hashlib.sha256(body.encode()).hexdigest()
        if f"{k}.json" in idx["files"] and idx["files"][f"{k}.json"]["sha256"] != sha:
            raise SystemExit(f"{k} is frozen with a different sha256; add a new manifest instead of editing it")
        f.write_text(body)
        idx["files"][f"{k}.json"] = {"sha256": sha, "runs": len(ms[k]["runs"]), "server": ms[k]["server"],
                                     "stage": ms[k]["stage"]}
    idx["order"] = order
    idx_p.write_text(json.dumps(idx, indent=1, sort_keys=True) + "\n")
    print(json.dumps({k: v["runs"] for k, v in idx["files"].items()}))


if __name__ == "__main__":
    main()
