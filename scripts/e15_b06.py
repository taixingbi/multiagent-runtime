"""B06 analysis: observation-mode retention (H4) and workflow_aware ablations, paired over the B05c seeds.

  uv run python scripts/e15_b06.py   -> results/e1_5/tables/b06.json

rows        B06 runs only (fig04 appends them to b05.json rows)
retention   (variant - native) / (white reference - native), per workload, on seed-mean goodput, plus per-seed values
            workflow_aware-app   vs white workflow_aware   (H4 threshold: >= 0.70)
            token_budget-black   vs white token_budget
paired      variant - reference goodput (and short p95 rel. on WL-M), paired-bootstrap 95% CI over the 3 seeds
"""
import glob
import json
from collections import defaultdict
from pathlib import Path

from e15_openloop import ROOT, boot_ci, run_metrics

RAW = ROOT / "results/e1_5/raw/confirm"
PAIRS = {"workflow_aware-app": "workflow_aware", "token_budget-black": "token_budget",
         "workflow_aware-noprio": "workflow_aware", "workflow_aware-noage": "workflow_aware"}


def main():
    rows = [run_metrics(Path(p)) for p in sorted(glob.glob(str(RAW / "B0[56]*"))) if (Path(p) / "meta.json").exists()]
    by = defaultdict(dict)
    for r in rows:
        by[(r["workload"], r["run"].split("_", 2)[2].rsplit("_s", 1)[0])][r["seed"]] = r
    out = {"rows": [r for r in rows if r["run"].startswith("B06_")], "retention": {}, "paired": {}}
    for wl in sorted({k[0] for k in by}):
        nat = by[(wl, "native")]
        for var, ref in PAIRS.items():
            V, R = by[(wl, var)], by[(wl, ref)]
            seeds = sorted(set(V) & set(R) & set(nat))
            dg = [V[s]["goodput"] - R[s]["goodput"] for s in seeds]
            e = {"seeds": seeds, "variant_mean": sum(V[s]["goodput"] for s in seeds) / len(seeds),
                 "ref_mean": sum(R[s]["goodput"] for s in seeds) / len(seeds),
                 "goodput_diff": dg, "goodput_diff_mean": sum(dg) / len(dg), "goodput_diff_ci95": boot_ci(dg)}
            if all(x[s].get("short_p95") for x in (V, R) for s in seeds):
                dp = [(V[s]["short_p95"] - R[s]["short_p95"]) / R[s]["short_p95"] for s in seeds]
                e |= {"short_p95_rel": dp, "short_p95_rel_mean": sum(dp) / len(dp), "short_p95_rel_ci95": boot_ci(dp)}
            for cls in ("long", "short"):
                if all(V[s].get(f"{cls}_completion") is not None for s in seeds):
                    e[f"{cls}_completion_mean"] = sum(V[s][f"{cls}_completion"] for s in seeds) / len(seeds)
            out["paired"][f"{wl} {var} vs {ref}"] = e
            if var in ("workflow_aware-app", "token_budget-black"):
                nm = sum(nat[s]["goodput"] for s in seeds) / len(seeds)
                gain_ref, gain_var = e["ref_mean"] - nm, e["variant_mean"] - nm
                per = [(V[s]["goodput"] - nat[s]["goodput"]) / (R[s]["goodput"] - nat[s]["goodput"])
                       if R[s]["goodput"] != nat[s]["goodput"] else None for s in seeds]
                out["retention"][f"{wl} {var}"] = {"native_mean": nm, "ref_gain": gain_ref, "variant_gain": gain_var,
                                                   "retention": gain_var / gain_ref if gain_ref else None,
                                                   "retention_per_seed": per}
    p = ROOT / "results/e1_5/tables/b06.json"
    p.write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps({k: v for k, v in out.items() if k != "rows"}, indent=1))


if __name__ == "__main__":
    main()
