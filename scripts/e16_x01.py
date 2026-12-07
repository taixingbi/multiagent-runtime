"""X01: exploratory T4 hybrid pilot summary (never pooled with the confirmatory matrix; T16-D08).

  uv run python scripts/e16_x01.py  -> results/e1_6/tables/x01.json

One seed (902), 10 workflows per run, D-heavy matched output. Reports each run's medians, ratios to X01's own T1,
and a naive composition check: does T4kKn2 / T1 ~= (T2kK / T1) x (T3n2 / T1)? T2k2 is not in X01, so the k = 2
composition uses the B00 pilot's T2k2 / T1 ratio (seed 901), labelled as cross-seed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts")]
from e16_metrics import run_metrics

RAW = ROOT / "results/e1_6/raw/explore"
TAB = ROOT / "results/e1_6/tables"


def main() -> None:
    cost = json.loads((TAB / "freeze.json").read_text())["cost_model"]
    runs = {r.name: run_metrics(r, cost)["summary"] for r in sorted(RAW.glob("X01_*")) if (r / "meta.json").exists()}
    t1 = runs["X01_T1_s902"]["wall_s_med"]
    keys = ("wall_s_med", "critical_path_s_med", "n_calls_med", "depth_med", "input_tokens_med", "uncached_tokens_med",
            "cached_frac_med", "output_tokens_med", "eff_decode_batch_med", "serial_equiv_s_med",
            "structure_ratio_med", "energy_j_med", "kv_peak_max", "failed")
    table = {n: {**{k: s.get(k) for k in keys}, "wall_over_T1": s["wall_s_med"] / t1} for n, s in runs.items()}
    b00 = json.loads((TAB / "b00.json").read_text())["runs"]
    r_k2 = b00["B00_P_heavy_T2k2_s901"]["wall_s_med"] / b00["B00_P_heavy_T1_s901"]["wall_s_med"]
    r_k4 = table["X01_T2k4_s902"]["wall_over_T1"]
    r_n2 = table["X01_T3n2_s902"]["wall_over_T1"]
    comp = {"T4k4n2": {"observed": table["X01_T4k4n2_s902"]["wall_over_T1"], "composed": r_k4 * r_n2},
            "T4k2n2": {"observed": table["X01_T4k2n2_s902"]["wall_over_T1"], "composed": r_k2 * r_n2,
                       "note": "T2k2 ratio from B00 pilot (seed 901): cross-seed"}}
    out = {"runs": table, "composition": comp,
           "layout_P0_over_P3_T4k2n2": table["X01_T4k2n2_P0_s902"]["wall_s_med"] / table["X01_T4k2n2_s902"]["wall_s_med"]}
    (TAB / "x01.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
