"""B00 analysis -> results/e1_6/tables/b00.json (pure post-processing of frozen B00 runs).

* per shape (isolated, c = 1, 2 seeds): median workflow latency -> SLO = 4 x median (workload_definitions.md 8);
  OUT-U: least-squares fit latency = a + b * sum(realized output tokens) -> per-workflow SLO = 4 x fit;
  volumes per workflow: V_total, V_uncached, V_decode; peak footprint F (verifier prompt + output);
  generator checks: cached fraction, realized output range.
* request-level targets: TTFT and per-request ITL p50 at 4 x the isolated W0 medians (adaptive law, P2).
* lambda0 (pre-registered rule): highest pilot rate with fixed L=16 attainment >= 0.85 and native <= 0.70; if none,
  the qualifying-closest rate (smallest shortfall), recorded with the reason.
* token-volume matched rates lambda_k = lambda0 * V_total(W0) / V_total(k).

  uv run python scripts/e16_b00.py [--root results/e1_6/raw/pilot]
"""

from __future__ import annotations

import argparse
import json
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from e16_metrics import ROOT, TAB, jl, q, run_metrics  # noqa: E402

MULT = 4.0


def shape_stats(dirs: list[Path]) -> dict:
    wfs, led = [], []
    for d in dirs:
        wfs += [w for w in jl(d / "workflows.jsonl") if w["status"] == "completed"]
        led += jl(d / "request_ledger.jsonl")
    by = {}
    for r in led:
        by.setdefault(r["workflow_id"], {})[r["order"]] = r
    vt, vu, vd, foot = [], [], [], []
    for stages in by.values():
        if len(stages) != 3:
            continue
        vt.append(sum(s["input_tokens"] + s["output_tokens"] for s in stages.values()))
        vu.append(sum(s["input_tokens"] - (s["cached_tokens"] or 0) + s["output_tokens"] for s in stages.values()))
        vd.append(sum(s["output_tokens"] for s in stages.values()))
        foot.append(max(s["input_tokens"] + s["output_tokens"] for s in stages.values()))
    lat = [w["latency_s"] for w in wfs]
    ok = [r for r in led if r["status"] == "ok"]
    out = {"n_wf": len(wfs), "lat_median_s": st.median(lat), "lat_p90_s": q(lat, .9), "slo_s": MULT * st.median(lat),
           "mult": MULT, "V_total": st.mean(vt), "V_uncached": st.mean(vu), "V_decode": st.mean(vd),
           "F_peak": st.mean(foot), "cached_frac": sum(r["cached_tokens"] or 0 for r in ok) / sum(r["input_tokens"] for r in ok),
           "ttft_median_ms": st.median(r["ttft_ms"] for r in ok if r["ttft_ms"]),
           "itl_median_ms": st.median(r["itl_p50_ms"] for r in ok if r.get("itl_p50_ms")),
           "out_min": min(r["output_tokens"] for r in ok), "out_max": max(r["output_tokens"] for r in ok),
           "failed_requests": len(led) - len(ok)}
    if any(w["real_out"] != [w["out_cap"]] * 3 for w in wfs):  # hidden output lengths: per-workflow fit
        xs = [sum(w["real_out"]) for w in wfs]
        mx, my = st.mean(xs), st.mean(lat)
        b = sum((x - mx) * (y - my) for x, y in zip(xs, lat, strict=True)) / sum((x - mx) ** 2 for x in xs)
        out["fit"] = [my - b * mx, b]
        res = [y - (out["fit"][0] + b * x) for x, y in zip(xs, lat, strict=True)]
        out["fit_r2"] = 1 - sum(e * e for e in res) / sum((y - my) ** 2 for y in lat)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(ROOT / "results/e1_6/raw/pilot"))
    a = ap.parse_args()
    base = Path(a.root)
    man = json.loads((ROOT / "configs/e1_6/B00.json").read_text())
    iso = {}
    for x in man["runs"]:
        if "iso" in x:
            iso.setdefault(x["shape"], []).append(base / x["name"])
    slo = {k: shape_stats(v) for k, v in iso.items()}
    w0 = slo["W0"]
    targets = {"ttft_ms": MULT * w0["ttft_median_ms"], "itl_ms": MULT * w0["itl_median_ms"]}
    pilot = []
    for x in man["runs"]:
        if "rate" in x:
            m = run_metrics(base / x["name"], slo)
            pilot.append({k: m[k] for k in ("run", "rate", "policy", "attainment", "goodput", "lat_p50", "lat_p95",
                                            "inflight_mean", "kv_peak", "throughput")})
    rates = sorted({p["rate"] for p in pilot})
    att = {(p["rate"], p["policy"]): p["attainment"] for p in pilot}
    qual = [lam for lam in rates if att[(lam, "fixed")] >= 0.85 and att[(lam, "native")] <= 0.70]
    if qual:
        lam0, why = max(qual), "highest rate meeting both conditions"
    else:
        short = {lam: max(0, 0.85 - att[(lam, "fixed")]) + max(0, att[(lam, "native")] - 0.70) for lam in rates}
        lam0 = min(short, key=lambda k: (short[k], -k))
        why = f"no rate met both conditions; closest (shortfall {short[lam0]:.3f})"
    matched = {k: lam0 * w0["V_total"] / v["V_total"] for k, v in slo.items() if k != "SHORT"}
    res = {"slo": slo, "request_targets": targets, "rate_pilot": pilot, "lambda0": lam0, "lambda0_reason": why,
           "lambda_matched": matched, "F_W0": w0["F_peak"]}
    TAB.mkdir(parents=True, exist_ok=True)
    (TAB / "b00.json").write_text(json.dumps(res, indent=1) + "\n")
    print(json.dumps({"lambda0": lam0, "why": why, "F_W0": round(w0["F_peak"]), "targets": targets,
                      "slo": {k: round(v["slo_s"], 2) for k, v in slo.items()},
                      "matched": {k: round(v, 3) for k, v in matched.items()},
                      "pilot": [(p["rate"], p["policy"], round(p["attainment"], 3)) for p in pilot]}, indent=1))


if __name__ == "__main__":
    main()
