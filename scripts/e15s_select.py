"""Pre-registered selections from pilot blocks (controller_design.md section 4). Pure post-processing.

  uv run python scripts/e15s_select.py cal   -> results/e1_5s/tables/b01_cal.json   (C1 L, C2 B, C1b TTFT target)
  uv run python scripts/e15s_select.py orc   -> results/e1_5s/tables/b01_orc.json   (O1 budget per workload)

cal: per controller, the candidate with the highest mean goodput over calibration seeds 801-802; ties (equal to
     3 decimals) go to the smaller value. orc: per workload, the highest goodput on seed 821; ties go to the budget
     closest to the frozen C2 budget, then the smaller.
"""

from __future__ import annotations

import json
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from e15s_metrics import ROOT, TAB, load_slo, run_metrics

PILOT = ROOT / "results/e1_5s/raw/pilot"
KEY = {"fixed": "limit", "token_budget": "budget", "aimd": "ttft_target_ms"}


def cal() -> None:
    man = json.loads((ROOT / "configs/e1_5s/B01_cal.json").read_text())
    slo = load_slo()
    rows = [run_metrics(PILOT / x["name"], slo) | {"args": x["policy_args"]} for x in man["runs"]]
    by: dict = {}
    for r in rows:
        by.setdefault((r["policy"], json.dumps(r["args"], sort_keys=True)), []).append(r)
    table = []
    for (pol, args), rs in by.items():
        a = json.loads(args)
        table.append({"policy": pol, "args": a, "value": a[KEY[pol]], "n": len(rs),
                      "goodput_mean": st.mean(x["goodput"] for x in rs),
                      "attainment_mean": st.mean(x["attainment"] for x in rs),
                      "lat_p95_mean": st.mean(x["lat_p95"] for x in rs if x["lat_p95"] is not None),
                      "inflight_mean": st.mean(x["inflight_mean"] for x in rs if x["inflight_mean"] is not None),
                      "kv_peak": max((x["kv_peak"] or 0) for x in rs)})
    best = {}
    for pol in KEY:
        cand = [t for t in table if t["policy"] == pol]
        best[pol] = min(cand, key=lambda t: (-round(t["goodput_mean"], 3), t["value"]))["args"]
    out = {"best": best, "table": sorted(table, key=lambda t: (t["policy"], t["value"]))}
    (TAB / "b01_cal.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps({"best": best, "table": [(t["policy"], t["value"], round(t["goodput_mean"], 3),
                                               round(t["attainment_mean"], 3)) for t in out["table"]]}, indent=1))


def orc() -> None:
    man = json.loads((ROOT / "configs/e1_5s/B01_orc.json").read_text())
    B = json.loads((TAB / "b01_cal.json").read_text())["best"]["token_budget"]["budget"]
    slo = load_slo()
    best, table = {}, []
    by: dict = {}
    for x in man["runs"]:
        wid = x["name"].split("_")[1]
        m = run_metrics(PILOT / x["name"], slo)
        by.setdefault(wid, []).append((x["policy_args"], m))
        table.append({"workload": wid, "budget": x["policy_args"]["budget"], "goodput": m["goodput"],
                      "attainment": m["attainment"], "inflight_mean": m["inflight_mean"], "kv_peak": m["kv_peak"]})
    from e15s_make_manifests import WORKLOADS, tag

    ids = {tag(w): w for w in WORKLOADS}
    for wtag, rs in by.items():
        args, _ = min(rs, key=lambda r: (-round(r[1]["goodput"], 3), abs(r[0]["budget"] - B), r[0]["budget"]))
        best[ids[wtag]] = args
    out = {"frozen_C2_budget": B, "best": best, "table": table}
    (TAB / "b01_orc.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps({"C2": B, "best": {k: v["budget"] for k, v in best.items()}}, indent=1))


if __name__ == "__main__":
    {"cal": cal, "orc": orc}[sys.argv[1]]()
