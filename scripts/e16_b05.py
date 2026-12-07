"""E1.6 B05 (natural regime, real tasks, seed 911) summary: performance + quality (T16-D10), local only.

  uv run python scripts/e16_b05.py  -> results/e1_6/tables/b05.json

One seed, so no between-seed CI. Accuracy contrasts vs T1 are paired by task (exact two-sided McNemar test).
Natural-regime wall-time ratios mix topology with workload (T2k4r runs 4 executors; T3n2 adds a round) and are
descriptive only; the structure ratio (wall / serial_equiv) is the topology-only part.
"""

from __future__ import annotations

import json
import sys
from math import comb
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts")]
from e16_metrics import run_metrics
from e16_quality import evaluate_run

RAW = ROOT / "results/e1_6/raw/main"
TAB = ROOT / "results/e1_6/tables"
KEYS = ("wall_s_med", "wall_s_p90", "serial_equiv_s_med", "structure_ratio_med", "eff_decode_batch_med",
        "energy_j_med", "gpu_busy_s_med", "cached_frac_med", "input_tokens_med", "output_tokens_med", "n_calls_med",
        "kv_peak_max", "kv_bound_max", "failed")


def mcnemar(b: int, c: int) -> float:
    n = b + c
    if n == 0:
        return 1.0
    return min(1.0, 2 * sum(comb(n, i) for i in range(min(b, c) + 1)) / 2 ** n)


def main() -> None:
    cost = json.loads((TAB / "freeze.json").read_text())["cost_model"]
    runs = {}
    for r in sorted(RAW.glob("B05_nat_*")):
        q = evaluate_run(r)
        s = run_metrics(r, cost)["summary"]
        runs[r.name.split("_")[2]] = {"run": r.name, "perf": {k: s.get(k) for k in KEYS},
                                       "quality": {k: q[k] for k in ("n", "accuracy", "by_domain", "termination",
                                                                     "extractable", "adherence")},
                                       "_rows": {x["task_id"]: x["correct"] for x in q["rows"]}}
    ref = runs["T1"]
    for lab, v in runs.items():
        v["gate"] = {"extractable_ge_0.90": v["quality"]["extractable"] >= 0.90,
                     "verifier_parsed_ge_0.95": v["quality"]["adherence"]["verifier"]["parsed"] >= 0.95}
        if lab == "T1":
            continue
        b = sum(1 for t, c in v["_rows"].items() if c and not ref["_rows"][t])
        c = sum(1 for t, x in v["_rows"].items() if not x and ref["_rows"][t])
        v["vs_T1"] = {"wall_ratio": v["perf"]["wall_s_med"] / ref["perf"]["wall_s_med"],
                      "demand_ratio": v["perf"]["serial_equiv_s_med"] / ref["perf"]["serial_equiv_s_med"],
                      "energy_ratio": v["perf"]["energy_j_med"] / ref["perf"]["energy_j_med"],
                      "acc_diff": v["quality"]["accuracy"] - ref["quality"]["accuracy"],
                      "only_this_correct": b, "only_T1_correct": c, "mcnemar_p": mcnemar(b, c)}
    for v in runs.values():
        v.pop("_rows")
    (TAB / "b05.json").write_text(json.dumps(runs, indent=1) + "\n")
    print(json.dumps({k: {"acc": v["quality"]["accuracy"], "gate": v["gate"], **v.get("vs_T1", {})}
                      for k, v in runs.items()}, indent=1))


if __name__ == "__main__":
    main()
