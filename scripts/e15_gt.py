"""Gate G-T: telemetry validation (protocol section 6). Reads results/e1_5/tables/run_summary_diag.jsonl.

  uv run python scripts/e15_gt.py

6.1 overhead   S-orig (GTorig_*) vs S-obs (GTobs_*), paired by (c, seed): mean throughput and TTFT p50 within +-3%,
               cached-token sums identical at c=16 and within 3% at c=24 (E15-D11), preemptions within +-1 per pair
6.2 consistency probe run (low pressure): BlockRemoved == 0; every run: peak cached blocks <= pool; no removal of an
               unknown hash
6.3 loss       no ZMQ sequence gaps in any event-recording run
6.4 residency  kv_block_* histogram counts present (> 0) in S-obs runs (descriptive use only)
Writes results/e1_5/tables/gt_report.json and prints the verdict.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
T = ROOT / "results/e1_5/tables"


def main() -> None:
    rows = {r["run"]: r for r in map(json.loads, (T / "run_summary_diag.jsonl").read_text().splitlines())}
    pairs = []
    for n, o in rows.items():
        if n.startswith("GTorig_"):
            b = rows.get(n.replace("GTorig_", "GTobs_"))
            if b:
                pairs.append((o, b))
    rel = lambda a, b: (b - a) / a if a else None
    per = []
    for o, b in pairs:
        per.append({"run": o["run"].replace("GTorig_", ""),
                    "thr_rel": rel(o["makespan_wf_per_s"], b["makespan_wf_per_s"]),
                    "ss_rel": rel(o.get("ss_wf_per_s"), b.get("ss_wf_per_s")) if o.get("ss_wf_per_s") else None,
                    "ttft_p50_rel": rel(o["ttft_p50"], b["ttft_p50"]),
                    "cached_equal": (o["cached_tokens"] == b["cached_tokens"]) if o["concurrency"] <= 16 else
                    abs(rel(o["cached_tokens"], b["cached_tokens"]) or 0) <= 0.03,  # E15-D11
                    "cached_off": o["cached_tokens"],
                    "cached_on": b["cached_tokens"], "preempt_off": o["preemptions"], "preempt_on": b["preemptions"]})
    mean = lambda k: sum(p[k] for p in per if p[k] is not None) / max(1, sum(p[k] is not None for p in per))
    by_c = {}
    for c in sorted({p["run"].split("_")[1] for p in per}):
        sub = [p for p in per if p["run"].split("_")[1] == c]
        by_c[c] = {"thr_rel": sum(p["thr_rel"] for p in sub) / len(sub),
                   "ttft_p50_rel": sum(p["ttft_p50_rel"] for p in sub) / len(sub)}
    overhead_ok = (all(abs(v["thr_rel"]) <= 0.03 and abs(v["ttft_p50_rel"]) <= 0.03 for v in by_c.values())
                   and all(p["cached_equal"] for p in per)
                   and all(abs((p["preempt_on"] or 0) - (p["preempt_off"] or 0)) <= 1 for p in per))
    obs = [r for n, r in rows.items() if n.startswith("GTev_")]  # event checks: E15-D12 runs (GTobs_ had 0 events)
    probe = next((r for r in obs if "probe" in r["run"]), None)
    cons = {"probe_removed": probe and probe.get("ev_removed"),
            "peak_le_pool": all(r.get("ev_peak_le_pool") for r in obs),
            "removed_unknown_hash": sum(r.get("ev_removed_unknown_hash") or 0 for r in obs)}
    cons["first_event_cleared"] = all((r.get("kv_events_meta") or {}).get("first_event") == "C" for r in obs)
    cons["stored_nonzero"] = all((r.get("ev_stored") or 0) > 0 for r in obs)
    cons_ok = (cons["probe_removed"] == 0 and cons["peak_le_pool"] and cons["removed_unknown_hash"] == 0
               and cons["first_event_cleared"] and cons["stored_nonzero"] and len(obs) >= 3)
    gaps = {r["run"]: (r.get("kv_events_meta") or {}).get("seq_gaps") for r in obs}
    loss_ok = all(g == 0 for g in gaps.values())
    res_ = {r["run"]: (r.get("kv_lifetime_n"), r.get("kv_idle_before_evict_n")) for n, r in rows.items()
            if n.startswith(("GTobs_", "GTev_"))}
    res_ok = any((a or 0) > 0 for a, _ in res_.values())
    rep = {"pairs": per, "by_concurrency": by_c, "overhead_pass": overhead_ok, "consistency": cons,
           "consistency_pass": cons_ok, "seq_gaps": gaps, "loss_pass": loss_ok, "residency_counts": res_,
           "residency_present": res_ok, "mean_thr_rel": mean("thr_rel") if per else None,
           "G_T_pass": overhead_ok and cons_ok and loss_ok}
    (T / "gt_report.json").write_text(json.dumps(rep, indent=1, default=str))
    print(json.dumps({k: v for k, v in rep.items() if k != "pairs"}, indent=1, default=str))


if __name__ == "__main__":
    main()
