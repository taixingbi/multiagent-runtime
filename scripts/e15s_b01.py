"""B01 analysis (G-E1.5s-P1): frozen-budget generalization (H1) and the pre-registered B02-scope rule.

  uv run python scripts/e15s_b01.py   -> results/e1_5s/tables/b01.json, b01_runs.jsonl

Per workload x controller (C0 native, C1 fixed, C1b AIMD, C2 W0-frozen budget, O1 per-workload oracle): mean SLO
attainment and goodput over seeds 831-833. Paired contrasts per seed (matched traces), absolute attainment points:
  regret = O1 - C2 (H1), C2 - C1, C2 - C0, C1b - C2. 95% intervals: paired bootstrap (10,000 resamples; coarse with
  n = 3) and t (df = 2). H1 "supported" if some single-dimension workload has regret >= 0.10 with both intervals
  excluding 0; "not supported" if every regret < 0.05 or every interval includes 0 (experimental_protocol.md 4).
Pressure at the frozen budget (descriptive): in-flight workflows, ITL p90, KV peak, uncached prefill and decode
tokens/s per workload under C2.
B02 scope (protocol 8): full/core if some regret >= 0.10 or |C2 - C1| >= 0.10 on any workload; else S1 + S7 only.
Holm (protocol 4): paired t p-values (df = 2, closed form) over the regret family, Holm-adjusted; H1_holm applies
the H1 rule with "CI excludes 0" replaced by p_Holm < 0.05.
Thermal/interference flags (protocol 5.5): mean SM clock < 0.9 x block median, or max temperature > 83 C.
"""

from __future__ import annotations

import json
import random
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from e15s_make_manifests import WORKLOADS, tag
from e15s_metrics import ROOT, TAB, load_slo, run_metrics

T975_DF2 = 4.303


def boot(d: list[float], n: int = 10000, seed: int = 1) -> list[float]:
    rng = random.Random(seed)
    m = sorted(sum(rng.choice(d) for _ in d) / len(d) for _ in range(n))
    return [m[int(0.025 * n)], m[int(0.975 * n) - 1]]


def tci(d: list[float]) -> list[float]:
    m = st.mean(d)
    h = T975_DF2 * st.stdev(d) / len(d) ** 0.5 if len(d) > 1 else float("inf")
    return [m - h, m + h]


def contrast(a: dict, b: dict) -> dict | None:
    seeds = sorted(set(a) & set(b))
    if not seeds:
        return None
    d = [a[s]["attainment"] - b[s]["attainment"] for s in seeds]
    g = [a[s]["goodput"] - b[s]["goodput"] for s in seeds]
    bi, ti = boot(d), tci(d)
    return {"seeds": seeds, "diff": d, "mean": st.mean(d), "boot95": bi, "t95": ti, "goodput_diff_mean": st.mean(g),
            "excl0": (bi[0] > 0 or bi[1] < 0) and (ti[0] > 0 or ti[1] < 0)}


def main() -> None:
    man = json.loads((ROOT / "configs/e1_5s/B01.json").read_text())
    slo = load_slo()
    base = ROOT / "results/e1_5s/raw/confirm"
    rows = []
    for x in man["runs"]:
        d = base / x["name"]
        if (d / "meta.json").exists():
            _, wtag, lab, _ = x["name"].split("_")
            rows.append(run_metrics(d, slo) | {"workload_tag": wtag, "ctrl": lab})
    clk = sorted(r["sm_clock_mean"] for r in rows if r.get("sm_clock_mean"))
    med = clk[len(clk) // 2] if clk else None
    for r in rows:
        r["flag"] = bool(med and r.get("sm_clock_mean") and r["sm_clock_mean"] < 0.9 * med) or (r.get("temp_max") or 0) > 83
    with (TAB / "b01_runs.jsonl").open("w") as f:
        f.writelines(json.dumps(r) + "\n" for r in rows)
    by: dict = {}
    for r in rows:
        by.setdefault((r["workload_tag"], r["ctrl"]), {})[r["seed"]] = r
    out = {"summary": {}, "contrasts": {}, "pressure": {}, "flags": [r["run"] for r in rows if r["flag"]],
           "n_runs": len(rows), "n_expected": len(man["runs"])}
    for wid in WORKLOADS:
        t = tag(wid)
        out["summary"][wid] = {c: {"n": len(v), "attainment": st.mean(x["attainment"] for x in v.values()),
                                   "goodput": st.mean(x["goodput"] for x in v.values()),
                                   "lat_p95": st.mean(x["lat_p95"] for x in v.values() if x["lat_p95"] is not None)}
                               for (w, c), v in by.items() if w == t}
        g = lambda c: by.get((t, c), {})
        out["contrasts"][wid] = {k: contrast(g(a), g(b)) for k, (a, b) in
                                 {"regret_O1_C2": ("O1", "C2"), "C2_minus_C1": ("C2", "C1"), "C2_minus_C0": ("C2", "C0"),
                                  "C1b_minus_C2": ("C1b", "C2")}.items()}
        c2 = list(g("C2").values())
        if c2:
            out["pressure"][wid] = {k: st.mean(x[k] for x in c2 if x.get(k) is not None) for k in
                                    ("inflight_mean", "itl_p90", "kv_peak", "uncached_prefill_tok_s", "decode_tok_s",
                                     "attainment", "cached_frac")}
    single = [w for w in WORKLOADS if w != "W0"]
    reg = {w: out["contrasts"][w]["regret_O1_C2"] for w in single if out["contrasts"][w]["regret_O1_C2"]}
    if any(r["mean"] >= 0.10 and r["excl0"] for r in reg.values()):
        h1 = "supported"
    elif all(r["mean"] < 0.05 for r in reg.values()) or not any(r["excl0"] for r in reg.values()):
        h1 = "not supported"
    else:
        h1 = "inconclusive"
    c21 = [abs(out["contrasts"][w]["C2_minus_C1"]["mean"]) for w in WORKLOADS if out["contrasts"][w]["C2_minus_C1"]]
    scope = ("full/core" if any(r["mean"] >= 0.10 for r in reg.values()) or any(x >= 0.10 for x in c21)
             else "reduced: S1 + S7 only")
    holm = holm_t(reg)
    h1_holm = "supported" if any(r["mean"] >= 0.10 and holm[w] < 0.05 for w, r in reg.items()) else "not supported"
    out |= {"H1": h1, "H1_holm": h1_holm, "regret_p_holm": {w: round(v, 4) for w, v in holm.items()},
            "B02_scope": scope,
            "regret_table": {w: [round(r["mean"], 3), [round(x, 3) for x in r["boot95"]], [round(x, 3) for x in r["t95"]]]
                             for w, r in reg.items()}}
    (TAB / "b01.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps({"H1": h1, "H1_holm": h1_holm, "p_holm": out["regret_p_holm"], "B02_scope": scope, "runs": f"{len(rows)}/{len(man['runs'])}", "flags": out["flags"],
                      "regret": out["regret_table"],
                      "attainment": {w: {c: round(v["attainment"], 3) for c, v in s.items()}
                                     for w, s in out["summary"].items()}}, indent=1))



def holm_t(reg: dict) -> dict:
    """Two-sided paired t p-values (df = 2: p = 1 - |t| / sqrt(2 + t^2)), Holm step-down adjusted."""
    raw = {}
    for w, r in reg.items():
        x = r["diff"]
        sd = st.stdev(x)
        if sd == 0:
            raw[w] = 1.0 if x[0] == 0 else 0.0
            continue
        t = st.mean(x) / (sd / len(x) ** 0.5)
        raw[w] = 1 - abs(t) / (2 + t * t) ** 0.5
    m, run, adj = len(raw), 0.0, {}
    for i, (w, pv) in enumerate(sorted(raw.items(), key=lambda kv: kv[1])):
        run = max(run, min(1.0, (m - i) * pv))
        adj[w] = run
    return adj


if __name__ == "__main__":
    main()
