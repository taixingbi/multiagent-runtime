"""Generate the frozen E1.5 manifests (configs/e1_5/*.json + manifest_index.json). Deterministic.

Each manifest: {"block", "stage", "server" (serving mode, src/e15/serving.py), "runs": [{"name", **e15_run args}]}.
Seeds are globally unique (distinct documents per run). Confirmatory manifests are added only after their pilot
(protocol section 3) and, once frozen, are never edited: a change means a new manifest name.

  uv run python scripts/e15_make_manifests.py
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "configs/e1_5"


def r(name: str, **kw) -> dict:
    return {"name": name, **kw}


def gt(prefix: str, server_events: bool, seed0: int) -> list[dict]:
    """Telemetry-validation overhead arm (protocol 6.1): WL-A at c=16 and c=24, 3 seeds each; same seeds in both arms."""
    runs = []
    for c in (16, 24):
        for k in range(3):
            runs.append(r(f"{prefix}_WLA_c{c}_s{seed0 + k}", stage="diag", workload="WL-A", concurrency=c,
                          seed=seed0 + k, kv_events=server_events))
    return runs


def manifests() -> dict[str, dict]:
    m: dict[str, dict] = {}
    # G-T: same seeds 101-103 under S-orig (flags off) and S-obs (flags on)
    m["GT_orig"] = {"block": "B01", "stage": "diag", "server": "S-orig", "runs": gt("GTorig", False, 101)}
    obs = gt("GTobs", True, 101)
    # event-consistency probe: tiny low-pressure run, nothing should be evicted (BlockRemoved == 0)
    obs.append(r("GTobs_probe_WLC_c1_s110", stage="diag", workload="WL-C", concurrency=1, n=4, seed=110,
                 kv_events=True))
    m["GT_obs"] = {"block": "B01", "stage": "diag", "server": "S-obs", "runs": obs}

    # G-T event checks after E15-D12 (subscriber binds): probe + one run at each pressure level, new seeds
    m["GT_events"] = {"block": "B01", "stage": "diag", "server": "S-obs", "runs": [
        r("GTev_probe_WLC_c1_s111", stage="diag", workload="WL-C", concurrency=1, n=4, seed=111, kv_events=True),
        r("GTev_WLA_c16_s104", stage="diag", workload="WL-A", concurrency=16, seed=104, kv_events=True),
        r("GTev_WLA_c24_s105", stage="diag", workload="WL-A", concurrency=24, seed=105, kv_events=True)]}
    pilot, s = [], 200
    for c in (8, 12, 16, 18, 20, 22, 24, 28, 32):
        s += 1
        pilot.append(r(f"B01p_WLA_c{c}_s{s}", stage="pilot", workload="WL-A", concurrency=c, seed=s, kv_events=True))
    for c in (24, 32):  # E1-style single synchronized wave of 32 workflows (H1b)
        s += 1
        pilot.append(r(f"B01p_WLA_wave_c{c}_n32_s{s}", stage="pilot", workload="WL-A", concurrency=c, n=32, stagger=0,
                       seed=s, kv_events=True))
    for wl in ("WL-B", "WL-C"):
        for c in (16, 24, 32, 40, 48):
            s += 1
            pilot.append(r(f"B01p_{wl.replace('-', '')}_c{c}_s{s}", stage="pilot", workload=wl, concurrency=c, seed=s,
                           kv_events=True))
    for wl, extra in (("WL-A", {}), ("WL-C", {}), ("WL-M", {"short_slots": 1})):  # isolated c=1 (SLO reference)
        s += 1
        tag = "WLM_short" if wl == "WL-M" else wl.replace("-", "")
        pilot.append(r(f"B01p_iso_{tag}_c1_s{s}", stage="pilot", workload=wl, concurrency=1, n=8, seed=s,
                       kv_events=True, **extra))
    m["B01_pilot"] = {"block": "B01", "stage": "pilot", "server": "S-obs", "runs": pilot}
    m["B01_confirm"] = {"block": "B01", "stage": "confirm", "server": "S-obs", "runs": b01_confirm(),
                        "note": "frozen 2026-12-04 from the B01 pilot (E15-D14): 5 points bracketing each cliff, "
                                "3 seeds, repetition-major order; plus E1-style single waves for H1b"}
    return m


def b01_confirm() -> list[dict]:
    pts = {"WL-A": (16, 20, 22, 24, 28), "WL-B": (24, 32, 36, 40, 48), "WL-C": (24, 32, 36, 40, 48)}
    runs, s = [], 300
    for rep in range(3):
        for wl, cs in pts.items():
            for c in cs:
                s += 1
                runs.append(r(f"B01c_{wl.replace('-', '')}_c{c}_r{rep + 1}_s{s}", stage="confirm", workload=wl,
                              concurrency=c, seed=s, kv_events=True))
        for c in (24, 32):
            s += 1
            runs.append(r(f"B01c_WLA_wave_c{c}_n32_r{rep + 1}_s{s}", stage="confirm", workload="WL-A", concurrency=c,
                          n=32, stagger=0, seed=s, kv_events=True))
    return runs


ORDER = ["GT_orig", "GT_obs", "GT_events", "B01_pilot", "B01_confirm"]


def dump(man: dict) -> str:
    return json.dumps(man, indent=1, sort_keys=True) + "\n"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    ms = manifests()
    assert set(ms) == set(ORDER)
    idx_p = OUT / "manifest_index.json"
    idx = json.loads(idx_p.read_text()) if idx_p.exists() else {"order": [], "files": {}}
    names = [x["name"] for k in ORDER for x in ms[k]["runs"]]
    seeds = [x["seed"] for k in ORDER for x in ms[k]["runs"] if not k.startswith("GT_")]
    assert len(names) == len(set(names)) and len(seeds) == len(set(seeds))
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
