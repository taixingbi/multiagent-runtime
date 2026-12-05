"""B02 cliff onsets vs the predictions pre-registered in E15-D15 (H1). Post-processing of run_summary_confirm.jsonl.

E15-D15 did not define "onset" operationally, so two rules are reported and the H1 verdict must hold under both
(E15-D17). Each gives a bracket [last stable c, next tested c] and onset = its midpoint:
  thr: from the plateau point (max mean steady-state throughput) upward, the last c whose mean throughput is still
       >= 0.90 x plateau (throughput below the plateau at low c is unsaturated, not a cliff);
  evc: last c with no dependent-prefix evictions in any run (event-derived, tier D).
  uv run python scripts/e15_b02_onsets.py
"""
import json
import statistics as st
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRED = {"B01c_WLA": 21.0, "B02_cap050": 10.5, "B02_cap075": 16.0, "B02_caphi": 34.0, "B02_len600": 65.0,
        "B02_out256": None, "B01c_WLC": None}
rows = [json.loads(x) for x in (ROOT / "results/e1_5/tables/run_summary_confirm.jsonl").read_text().splitlines()]
arms = defaultdict(lambda: defaultdict(list))
for r in rows:
    n = r["run"]
    if "wave" in n:
        continue
    key = "_".join(n.split("_")[:2])
    arms[key][r["concurrency"]].append(r)
out = {}
for key, pts in arms.items():
    cs = sorted(pts)
    ss = {c: st.mean(x["ss_wf_per_s"] for x in pts[c]) for c in cs}
    ev = {c: sum(x["dep_evicted_before_submit"] + x["dep_evicted_while_queued"] for x in pts[c]) for c in cs}
    plateau = max(ss.values())
    pred = PRED.get(key)

    c_peak = max(cs, key=lambda c: ss[c])

    def bracket(ok, start=cs[0]):
        last = None
        for c in [c for c in cs if c >= start]:
            if not ok(c):
                break
            last = c
        nxt = next((c for c in cs if last is not None and c > last), None)
        on = (last + nxt) / 2 if last is not None and nxt is not None else None
        return {"bracket": [last, nxt], "onset": on,
                "err_pct": None if pred is None or on is None else round(100 * (on - pred) / pred, 1)}
    out[key] = {"pool_blocks": pts[cs[0]][0]["pool_blocks"], "points": {c: {"ss": round(ss[c], 3), "dep_evicted": ev[c],
                "cached_frac": round(st.mean(x["cached_frac"] for x in pts[c]), 3), "n": len(pts[c])} for c in cs},
                "pred": pred, "thr": bracket(lambda c: ss[c] >= 0.9 * plateau, c_peak),
                "evc": bracket(lambda c: ev[c] == 0)}
p = ROOT / "results/e1_5/tables/b02_onsets.json"
p.write_text(json.dumps(out, indent=1) + "\n")
for k, v in out.items():
    print(f"{k:12s} pool={v['pool_blocks']:5d} pred={v['pred']} thr={v['thr']} evc={v['evc']}")
