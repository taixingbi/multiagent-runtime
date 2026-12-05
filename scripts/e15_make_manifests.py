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
    m.update(b02())
    m["B03"] = b03()
    m["B04"] = b04()
    m["B05_rate"] = b05_rate()
    m["B05_tune"] = b05_tune()
    m["B05_confirm"] = b05_confirm()
    m["B06"] = b06()
    return m


# best pilot-goodput value per policy and workload (B05_tune, E15-D24); ties broken by higher completion
B05_BEST = {
    "WL-A": {"fixed": 0, "token_budget": 0, "kv_threshold": 0, "aimd": 1, "workflow_aware": 0},
    "WL-M": {"fixed": 0, "token_budget": 0, "kv_threshold": 0, "aimd": 1, "workflow_aware": 0},
}
B05_SEEDS = {"WL-A": (721, 722, 723), "WL-M": (731, 732, 733)}
B05_POLS = ["native", "fixed", "token_budget", "kv_threshold", "aimd", "workflow_aware"]


def b05_params(wl, pol):
    return {} if pol == "native" else B05_GRID[pol][B05_BEST[wl][pol]]


def b05_confirm() -> dict:
    """6 policies x 2 workloads x 3 seeds, white mode, matched arrival trace per seed; seed-major, policy order
    rotated per seed (drift does not align with policy)."""
    runs = []
    for k in range(3):
        for wl in ("WL-A", "WL-M"):
            seed = B05_SEEDS[wl][k]
            for pol in B05_POLS[k * 2:] + B05_POLS[:k * 2]:
                runs.append(ol(f"B05c_{wl.replace('-', '')}_{pol}_s{seed}", wl, pol, b05_params(wl, pol), seed,
                               "confirm"))
    return {"block": "B05", "stage": "confirm", "server": "S-obs", "runs": runs,
            "note": "frozen 2026-12-05 (E15-D24) from B05_tune; acceptance criteria in gate_e15a.md"}


def b06() -> dict:
    """B06 observability (H4) and ablations, same seeds as B05_confirm (pairs with its white and native runs):
    workflow_aware in app mode (no telemetry, no kv_hi); best black-capable footprint policy (token_budget, footprint
    learned from responses); ablations of workflow_aware (white): no class priority, no aging."""
    runs = []
    for k in range(3):
        for wl in ("WL-A", "WL-M"):
            seed, tag = B05_SEEDS[wl][k], wl.replace("-", "")
            wa = {kk: v for kk, v in b05_params(wl, "workflow_aware").items() if kk != "kv_hi"}
            runs.append(ol(f"B06_{tag}_workflow_aware-app_s{seed}", wl, "workflow_aware", wa, seed, "confirm",
                           obs="app"))
            runs.append(ol(f"B06_{tag}_token_budget-black_s{seed}", wl, "token_budget",
                           b05_params(wl, "token_budget"), seed, "confirm", obs="black"))
            runs.append(ol(f"B06_{tag}_workflow_aware-noprio_s{seed}", wl, "workflow_aware",
                           {**b05_params(wl, "workflow_aware"), "class_priority": False}, seed, "confirm"))
            runs.append(ol(f"B06_{tag}_workflow_aware-noage_s{seed}", wl, "workflow_aware",
                           {**b05_params(wl, "workflow_aware"), "age_s": None}, seed, "confirm"))
    return {"block": "B06", "stage": "confirm", "server": "S-obs", "runs": runs,
            "note": "frozen 2026-12-05 (E15-D24) with B05_confirm, before any confirmatory data"}


POOL = 74592  # S-obs KV pool, tokens (4,662 blocks x 16)
B05_WL = {"WL-A": {"rate": 0.8, "short_frac": 0.0}, "WL-M": {"rate": 1.4, "short_frac": 0.5}}  # E15-D23
B05_GRID = {  # frozen in docs/e1_5/gate_e15a.md before any tuning data: 2 values per tunable policy
    "fixed": [{"limit": 16}, {"limit": 20}],
    "token_budget": [{"budget": round(0.85 * POOL)}, {"budget": POOL}],
    "kv_threshold": [{"theta": 0.80}, {"theta": 0.90}],
    "aimd": [{"ttft_target_ms": 1000, "start": 8}, {"ttft_target_ms": 2000, "start": 8}],
    "workflow_aware": [{"pool_tokens": POOL, "eta": 0.85, "age_s": 20, "kv_hi": 0.95},
                       {"pool_tokens": POOL, "eta": 1.0, "age_s": 20, "kv_hi": 0.95}],
}


def ol(name, wl, policy, params, seed, stage, obs="white"):
    return r(name, stage=stage, workload=wl, loop="open", duration=240, drain_cap=120, policy=policy,
             policy_args=params, obs=obs, profile="configs/e1_5/profile_hist.json", seed=seed, kv_events=True,
             **B05_WL[wl])


def b05_tune() -> dict:
    """Equal tuning budget (E15-D22/D23): each tunable policy x 2 values x 2 workloads on one pilot seed per workload
    (same arrival trace for every policy)."""
    runs = []
    for wl, seed in (("WL-A", 711), ("WL-M", 712)):
        for pol, vals in B05_GRID.items():
            for i, v in enumerate(vals):
                runs.append(ol(f"B05t_{wl.replace('-', '')}_{pol}_v{i}_s{seed}", wl, pol, v, seed, "pilot"))
    return {"block": "B05", "stage": "pilot", "server": "S-obs", "runs": runs,
            "note": "tuning, frozen 2026-12-05 (E15-D23); best value per policy and workload by pilot goodput"}


def b05_rate() -> dict:
    """B05 rate pilot (E15-D21): open loop, native admission, to choose the offered rate per workload (pilot seeds,
    disjoint from confirmatory seeds). WL-A sustained capacity is ~0.85 wf/s below the cliff (B01_confirm)."""
    runs, s = [], 700
    for wl, sf, rates in (("WL-A", 0.0, (0.6, 0.8, 1.0)), ("WL-M", 0.5, (1.0, 1.4))):
        for lam in rates:
            s += 1
            tag = wl.replace("-", "")
            runs.append(r(f"B05r_{tag}_rate{lam}_native_s{s}", stage="pilot", workload=wl, loop="open", rate=lam,
                          duration=240, drain_cap=120, short_frac=sf, policy="native", obs="white",
                          profile="configs/e1_5/profile_hist.json", seed=s, kv_events=True))
    return {"block": "B05", "stage": "pilot", "server": "S-obs", "runs": runs,
            "note": "rate pilot, native only; frozen 2026-12-05 (E15-D21)"}


def b04() -> dict:
    """B04 class interference (E15-D19). WL-M on S-obs: short-class share {25, 50, 75, 100}% of client slots x load
    c in {16, 24} x 3 seeds (0% short = WL-A, already in B01_confirm at c = 16 and 24); isolated c = 1 references for
    each class x 3 (SLO basis, protocol 4)."""
    runs, s = [], 600
    for rep in range(3):
        for c in (16, 24):
            for pct in (25, 50, 75, 100):
                s += 1
                runs.append(r(f"B04_WLM_short{pct}_c{c}_r{rep + 1}_s{s}", stage="confirm", workload="WL-M",
                              concurrency=c, short_slots=c * pct // 100, seed=s, kv_events=True))
        for wl, extra, tag in (("WL-A", {}, "WLA_long"), ("WL-M", {"short_slots": 1}, "WLM_short")):
            s += 1
            runs.append(r(f"B04_iso_{tag}_c1_r{rep + 1}_s{s}", stage="confirm", workload=wl, concurrency=1, n=8,
                          seed=s, kv_events=True, **extra))
    return {"block": "B04", "stage": "confirm", "server": "S-obs", "runs": runs,
            "note": "frozen 2026-12-05 (E15-D19) before any B03 or B04 data was analysed; repetition-major order"}


def b03() -> dict:
    """B03 dependency delay (H2, E15-D18). WL-A on S-obs; pressure from B01_confirm (onset c* = 21):
    low c=8 (peak KV < 0.5), med c=16 (peak KV ~0.76, no evictions), high c=20 (just below the cliff, no evictions at
    gap 0). Delay = sleep between a parent's end and its child's submission. WL-I: matched independent requests."""
    runs, s = [], 500
    press = {"low": 8, "med": 16, "high": 20}
    for rep in range(3):
        for p, c in press.items():
            for g in (0, 0.5, 1, 2, 5, 10):
                s += 1
                runs.append(r(f"B03_WLA_{p}_c{c}_gap{g}_r{rep + 1}_s{s}", stage="confirm", workload="WL-A",
                              concurrency=c, gap=g, seed=s, kv_events=True))
            for g in (0, 5):
                s += 1
                runs.append(r(f"B03_WLI_{p}_c{c}_gap{g}_r{rep + 1}_s{s}", stage="confirm", workload="WL-I",
                              concurrency=c, gap=g, seed=s, kv_events=True))
    return {"block": "B03", "stage": "confirm", "server": "S-obs", "runs": runs,
            "note": "frozen 2026-12-05 (E15-D18): pressure levels from B01_confirm; repetition-major order"}


def b02() -> dict[str, dict]:
    """B02 root cause (E15-D15, predictions pre-registered before data). Capacity arms bracket the predicted cliff
    c* = pool / F (WL-A F ~ 3,550 tokens); input/output-length arms run on S-obs (1.0x pool)."""
    out, s = {}, 400

    def arm(key, server, wl, cs, **kw):
        nonlocal s
        runs = []
        for rep in range(3):
            for c in cs:
                s += 1
                tag = "_".join(f"{k}{v}" for k, v in kw.items() if k in ("doc_words", "out_tokens"))
                runs.append(r(f"B02_{key}_{wl.replace('-', '')}_{tag + '_' if tag else ''}c{c}_r{rep + 1}_s{s}",
                              stage="confirm", workload=wl, concurrency=c, seed=s, kv_events=True, **kw))
        out[f"B02_{key}"] = {"block": "B02", "stage": "confirm", "server": server, "runs": runs}

    arm("len600", "S-obs", "WL-A", (40, 56, 64, 72, 88), doc_words=600)
    arm("out256", "S-obs", "WL-C", (24, 28, 32, 36, 40), out_tokens=256)
    arm("cap050", "S-cap-050", "WL-A", (6, 8, 10, 12, 16))
    arm("cap075", "S-cap-075", "WL-A", (12, 14, 16, 18, 22))
    arm("caphi", "S-cap-hi", "WL-A", (24, 28, 32, 36, 40))
    return out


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


ORDER = ["GT_orig", "GT_obs", "GT_events", "B01_pilot", "B01_confirm", "B02_len600", "B02_out256", "B02_cap050",
         "B02_cap075", "B02_caphi", "B03", "B04", "B05_rate", "B05_tune", "B05_confirm", "B06"]


def dump(man: dict) -> str:
    return json.dumps(man, indent=1, sort_keys=True) + "\n"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    ms = manifests()
    assert set(ms) == set(ORDER)
    idx_p = OUT / "manifest_index.json"
    idx = json.loads(idx_p.read_text()) if idx_p.exists() else {"order": [], "files": {}}
    names = [x["name"] for k in ORDER for x in ms[k]["runs"]]
    # open-loop policy comparisons share a seed on purpose (matched arrival trace, protocol 3); count each such
    # seed once, and still require it to be distinct from every other run's seed
    closed = [x["seed"] for k in ORDER for x in ms[k]["runs"] if not k.startswith("GT_") and x.get("loop") != "open"]
    seeds = closed + sorted({x["seed"] for k in ORDER for x in ms[k]["runs"] if x.get("loop") == "open"})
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
