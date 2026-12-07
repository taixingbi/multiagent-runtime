"""E1.6 confirmatory analysis, B01-B04 (experimental_protocol.md 5, 5a). Written before any B01 data.

  uv run python scripts/e16_analyze.py [--block B01 ...]  -> results/e1_6/tables/main.json (+ per-block tables)

Unit = run (20 workflows); per run the statistic is the median workflow wall time. Ratios are taken per seed against
the reference at the same work point and seed, then summarised over seeds 911-913 (mean; paired bootstrap over
seeds and t interval, df = 2). Demand/structure decomposition uses the frozen cost model (tables/freeze.json).
Pilot (B00) and exploratory (X01) runs are never read here.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import statistics as st
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts")]
from e16_metrics import run_metrics

RAW = Path(os.environ.get("E16_MAIN_RAW", ROOT / "results/e1_6/raw/main"))  # overrides only for offline tests
TAB = Path(os.environ.get("E16_TAB", ROOT / "results/e1_6/tables"))
SEEDS = (911, 912, 913)
T95 = 4.303  # t(0.975, df = 2)


def ci(xs: list[float]) -> dict:
    m = st.mean(xs)
    sd = st.stdev(xs) if len(xs) > 1 else 0.0
    rnd = random.Random(20261207)
    boots = sorted(st.mean(rnd.choice(xs) for _ in xs) for _ in range(10_000))
    return {"mean": m, "per_seed": xs, "t95": [m - T95 * sd / len(xs) ** 0.5, m + T95 * sd / len(xs) ** 0.5],
            "boot95": [boots[249], boots[9749]]}


def p_t(xs: list[float], mu: float) -> float:
    """Two-sided one-sample t p-value, df = 2 (closed form: p = 1 - |t| / sqrt(2 + t^2))."""
    sd = st.stdev(xs)
    if sd == 0:
        return 0.0 if st.mean(xs) != mu else 1.0
    t = (st.mean(xs) - mu) / (sd / len(xs) ** 0.5)
    return 1 - abs(t) / (2 + t * t) ** 0.5


def holm(ps: dict) -> dict:
    out, run = {}, 0.0
    for i, (k, p) in enumerate(sorted(ps.items(), key=lambda kv: kv[1])):
        run = max(run, min(1.0, (len(ps) - i) * p))
        out[k] = run
    return out


def load(cost: dict) -> dict:
    """{(block, point, label, layout, seed): metrics}"""
    out = {}
    for r in sorted(RAW.glob("B0[1-4]_*")):
        if not (r / "meta.json").exists():
            continue
        blk, point, label, layout, s = r.name.split("_")
        m = run_metrics(r, cost)
        out[(blk, point, label, layout, int(s[1:]))] = m
    return out


def find(data: dict, point: str, label: str, layout: str) -> dict:
    """Seed -> run summary for a condition, from whichever block ran it."""
    return {k[4]: v["summary"] for k, v in data.items() if k[1:4] == (point, label, layout)}


def ratio(data, num: tuple, den: tuple, key: str = "wall_s_med") -> dict | None:
    a, b = find(data, *num), find(data, *den)
    seeds = [s for s in SEEDS if s in a and s in b and a[s][key] and b[s][key]]
    if len(seeds) < 2:
        return None
    return ci([a[s][key] / b[s][key] for s in seeds])


def diff(data, num: tuple, den: tuple, key: str) -> dict | None:
    a, b = find(data, *num), find(data, *den)
    seeds = [s for s in SEEDS if s in a and s in b and a[s][key] is not None and b[s][key] is not None]
    if len(seeds) < 2:
        return None
    return ci([a[s][key] - b[s][key] for s in seeds])


def conditions(data: dict) -> list[dict]:
    rows = []
    for cond in sorted({k[1:4] for k in data}):
        ss = [v["summary"] for k, v in data.items() if k[1:4] == cond]
        keys = [k for k in ss[0] if k.endswith("_med") or k in ("kv_peak_max", "kv_bound_max", "wall_s_p90")]
        rows.append({"point": cond[0], "label": cond[1], "layout": cond[2], "n_runs": len(ss),
                     **{k: st.mean(s[k] for s in ss if s.get(k) is not None) if any(s.get(k) is not None for s in ss)
                        else None for k in keys}})
    return rows


def decomposition(data: dict) -> list[dict]:
    """Per condition vs T1 at the same point and layout (B03 T1 at its layout; others P3): wall, demand, structure."""
    out = []
    for point, label, layout in sorted({k[1:4] for k in data}):
        ref = (point, "T1", layout if point == "loop" else "P3")
        if (point, label, layout) == ref:
            continue
        w = ratio(data, (point, label, layout), ref)
        d = ratio(data, (point, label, layout), ref, "serial_equiv_s_med")
        s = ratio(data, (point, label, layout), ref, "structure_ratio_med")
        if w:
            out.append({"point": point, "label": label, "layout": layout, "ref": ref, "wall_ratio": w,
                        "demand_ratio": d, "structure_ratio_rel": s,
                        "input_ratio": ratio(data, (point, label, layout), ref, "input_tokens_med"),
                        "uncached_ratio": ratio(data, (point, label, layout), ref, "uncached_tokens_med"),
                        "calls_ratio": ratio(data, (point, label, layout), ref, "n_calls_med"),
                        "critical_path_ratio": ratio(data, (point, label, layout), ref, "critical_path_s_med")})
    return out


def hypotheses(data: dict, keep_k8: bool) -> dict:
    H = {}
    r = ratio(data, ("heavy", "T2k4", "P3"), ("heavy", "T1", "P3"))
    H["H1"] = {"contrast": "T2k4/T1 wall, D-heavy", "r": r,
               "verdict": None if not r else ("supported" if r["mean"] <= 0.60 and r["t95"][1] < 0.80
                                              else "not supported" if r["mean"] >= 0.80 else "inconclusive")}
    rh = {k: ratio(data, ("heavy", f"T2k{k}", "P3"), ("heavy", "T1", "P3")) for k in (2, 4, 8)}
    rl = ratio(data, ("light", "T2k4", "P3"), ("light", "T1", "P3"))
    a = (rl["mean"] - rh[4]["mean"]) if rl and rh[4] else None
    b = ((rh[4]["mean"] - rh[8]["mean"]) / (rh[2]["mean"] - rh[4]["mean"])
         if keep_k8 and all(rh.values()) and rh[2]["mean"] != rh[4]["mean"] else None)
    H["H2"] = {"a_light_minus_heavy": a, "b_k8_over_k4_gain": b, "r_heavy": rh, "r_light_k4": rl,
               "r_light_all": {k: ratio(data, ("light", f"T2k{k}", "P3"), ("light", "T1", "P3")) for k in (2, 4, 8)},
               "verdict": None if a is None else ("supported" if a >= 0.15 and (b is None or b < 0.5)
                                                  else "not supported" if a < 0.05 or (b is not None and b >= 1)
                                                  else "inconclusive"),
               "note": None if b is not None else "k = 8 dropped by the pilot rule or missing: H2(b) not evaluated"}
    r2, r3 = (ratio(data, ("heavy", f"T3n{n}", "P3"), ("heavy", "T1", "P3")) for n in (2, 3))
    ps = holm({"T3n2": p_t(r2["per_seed"], 1.0), "T3n3": p_t(r3["per_seed"], 1.0)}) if r2 and r3 else {}
    H["H3"] = {"r_n2": r2, "r_n3": r3, "p_holm": ps,
               "verdict": None if not (r2 and r3) else
               ("supported" if r2["mean"] >= 1.05 and r3["mean"] >= 1.05 and r2["t95"][0] > 1 and r3["t95"][0] > 1
                and all(p < 0.05 for p in ps.values()) and r3["mean"] > r2["mean"]
                else "not supported" if r2["mean"] <= 1.0 or r3["mean"] <= 1.0 else "inconclusive")}
    peaks = [v["summary"]["kv_peak_max"] for v in data.values() if v["summary"]["kv_peak_max"] is not None]
    H["H4"] = {"max_kv_peak": max(peaks) if peaks else None, "n_runs": len(peaks),
               "verdict": None if not peaks else ("supported" if max(peaks) < 0.5 else "not supported")}
    d5 = {n: diff(data, ("loop", f"T3n{n}u", "P3"), ("loop", f"T3n{n}u", "P0"), "cached_frac_med") for n in (2, 3)}
    ps5 = holm({n: p_t(v["per_seed"], 0.0) for n, v in d5.items() if v})
    H["H5"] = {"diff_P3_minus_P0": d5, "p_holm": ps5,
               "verdict": None if not all(d5.values()) else
               ("supported" if all(v["mean"] >= 0.20 and v["t95"][0] > 0 for v in d5.values())
                and all(p < 0.05 for p in ps5.values())
                else "not supported" if any(v["mean"] < 0.05 for v in d5.values()) else "inconclusive")}
    rp = ratio(data, ("heavy", "T2k4p", "P3"), ("heavy", "T2k4", "P3"))
    r0 = ratio(data, ("heavy", "T2k4", "P0"), ("heavy", "T2k4", "P3"))
    within = lambda x: abs(x["mean"] - 1) < 0.10 and x["t95"][0] > 0.85 and x["t95"][1] < 1.15
    outside = lambda x: x["t95"][0] > 1.10 or x["t95"][1] < 0.90
    H["H6"] = {"partition_over_shared": rp, "P0_over_P3": r0,
               "extra": {"T2k4_P2_over_P3": ratio(data, ("heavy", "T2k4", "P2"), ("heavy", "T2k4", "P3")),
                         "T3n2_P0_over_P3": ratio(data, ("heavy", "T3n2", "P0"), ("heavy", "T3n2", "P3")),
                         "T3n2_P2_over_P3": ratio(data, ("heavy", "T3n2", "P2"), ("heavy", "T3n2", "P3"))},
               "verdict": None if not (rp and r0) else ("supported" if within(rp) and within(r0)
                                                        else "not supported" if outside(rp) or outside(r0)
                                                        else "inconclusive")}
    return H


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--block", nargs="*", default=None)
    a = ap.parse_args()
    fz = json.loads((TAB / "freeze.json").read_text())
    data = load(fz["cost_model"])
    if a.block:
        data = {k: v for k, v in data.items() if k[0] in a.block}
    out = {"n_runs": len(data), "blocks": sorted({k[0] for k in data}),
           "failed_workflows": sum(v["summary"]["failed"] for v in data.values()),
           "conditions": conditions(data), "decomposition": decomposition(data),
           "hypotheses": hypotheses(data, fz["keep_k8"])}
    name = "main.json" if not a.block else f"main_{'_'.join(a.block)}.json"
    (TAB / name).write_text(json.dumps(out, indent=1, default=str) + "\n")
    print(json.dumps({"n_runs": out["n_runs"], "failed_workflows": out["failed_workflows"],
                      "verdicts": {h: v["verdict"] for h, v in out["hypotheses"].items()}}, indent=1))


if __name__ == "__main__":
    main()
