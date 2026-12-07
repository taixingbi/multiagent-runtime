"""B00 analysis and the G-E1.6-P1 freeze (experimental_protocol.md 3, 6; T16-D08..D10).

  uv run python scripts/e16_b00.py   -> results/e1_6/tables/b00.json, and tables/freeze.json only if the gate passes

Validation checks (all must pass, else the gate FAILS and nothing is frozen):
  V-graph     every workflow's call count and depth match its topology
  V-fixed     fixed-length requests generate exactly max_tokens
  V-cold      every workflow's planner request has cached_tokens == 0 (per-workflow cache reset works)
  V-errors    no request errors in any B00 run
  V-concur    T2 runs: peak in-flight == k in >= 90% of workflows; median executor start spread < 0.2 s
  V-cadence   gpu.csv median interval <= 0.15 s; metrics_ts median interval <= 0.40 s
  V-overhead  |median wall (samplers on) / (off) - 1| <= 0.02 (V5 vs V6)
  V-cache     P3 loop (V_T3n3u_P3): >= 90% of non-first requests have cached >= 0.9 x the previous request's input;
              T2 shared P3: executor cached >= 0.8 x planner input in >= 90% of executor requests
Pilot rules (protocol 3): E_heavy, E_loop, keep_k8. Cost model (T16-D09): fitted on pilot requests that ran alone.
B05 quality gate (T16-D10): every natural pilot topology has extractable final answers >= 0.90 and verifier JSON
parsed >= 0.95; otherwise B05 is not frozen (the rest continues).
"""

from __future__ import annotations

import itertools
import json
import os
import statistics as st
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts")]
from e16_metrics import fit_cost, gpu_rows, jl, run_metrics
from e16_quality import evaluate_run

RAW = Path(os.environ.get("E16_B00_RAW", ROOT / "results/e1_6/raw/pilot"))  # override only for offline tests
TAB = Path(os.environ.get("E16_B00_TAB", ROOT / "results/e1_6/tables"))


def expected_calls(label: str, k: int, n: int) -> tuple[int, int]:
    t = label[:2]
    return {"T1": (3, 3), "T2": (k + 2, 3), "T3": (2 * n + 1, 2 * n + 1), "T4": (1 + n * (k + 1), 2 * n + 1)}[t]


def main() -> None:
    runs = sorted(p for p in RAW.glob("B00_*") if (p / "meta.json").exists())
    checks: dict[str, dict] = {}
    per_run = {}
    graph_bad, fixed_bad, cold_bad, err = [], [], [], []
    for r in runs:
        meta = json.loads((r / "meta.json").read_text())
        led, wfs = jl(r / "request_ledger.jsonl"), jl(r / "workflows.jsonl")
        per_run[r.name] = run_metrics(r)["summary"]
        for w in wfs:
            ec, ed = expected_calls(w["topology"], w["k"], w["n"])
            if (w["n_calls"], w["depth"]) != (ec, ed):
                graph_bad.append((r.name, w["workflow_id"], w["n_calls"], w["depth"]))
        for q in led:
            if q["status"] != "ok":
                err.append((r.name, q["node"], q["error"]))
            if q["fixed_output"] and q["output_tokens"] != q["max_tokens"]:
                fixed_bad.append((r.name, q["node"], q["output_tokens"], q["max_tokens"]))
            if q["role"] == "planner" and (q["cached_tokens"] or 0) != 0 and not meta["args"].get("warm"):
                cold_bad.append((r.name, q["workflow_id"], q["cached_tokens"]))
    checks["V-graph"] = {"pass": not graph_bad, "bad": graph_bad[:5]}
    checks["V-fixed"] = {"pass": not fixed_bad, "bad": fixed_bad[:5]}
    checks["V-cold"] = {"pass": not cold_bad, "bad": cold_bad[:5]}
    checks["V-errors"] = {"pass": not err, "bad": err[:5]}

    conc = {}
    for r in runs:
        wfs = jl(r / "workflows.jsonl")
        if not wfs or wfs[0]["topology"][:2] != "T2":
            continue
        k = wfs[0]["k"]
        led = jl(r / "request_ledger.jsonl")
        spreads = []
        for w in wfs:
            st_ = [q["t_start"] for q in led if q["workflow_id"] == w["workflow_id"] and q["role"] == "executor"]
            spreads.append(max(st_) - min(st_))
        conc[r.name] = {"k": k, "peak_eq_k": sum(w["peak_inflight"] == k for w in wfs) / len(wfs),
                        "start_spread_med_s": st.median(spreads)}
    checks["V-concur"] = {"pass": bool(conc) and all(v["peak_eq_k"] >= 0.9 and v["start_spread_med_s"] < 0.2
                                                       for v in conc.values()), "runs": conc}

    cad = {}
    for r in runs:
        g = gpu_rows(r)
        kv = jl(r / "metrics_ts.jsonl")
        if len(g) > 2 and len(kv) > 2:
            cad[r.name] = {"gpu_dt": st.median(b[0] - a[0] for a, b in itertools.pairwise(g)),
                           "poll_dt": st.median(b["t"] - a["t"] for a, b in itertools.pairwise(kv))}
    checks["V-cadence"] = {"pass": bool(cad) and all(v["gpu_dt"] <= 0.15 and v["poll_dt"] <= 0.40
                                                       for v in cad.values()),
                           "worst_gpu_dt": max((v["gpu_dt"] for v in cad.values()), default=None),
                           "worst_poll_dt": max((v["poll_dt"] for v in cad.values()), default=None)}

    on, off = per_run.get("B00_V_T1_samp_s900"), per_run.get("B00_V_T1_nosamp_s900")
    ratio = on["wall_s_med"] / off["wall_s_med"] if on and off else None
    checks["V-overhead"] = {"pass": ratio is not None and abs(ratio - 1) <= 0.02, "on_over_off": ratio}

    loop_ok = loop_n = 0
    p3 = RAW / "B00_V_T3n3u_P3_s900"
    for wid in {q["workflow_id"] for q in jl(p3 / "request_ledger.jsonl")}:
        qs = sorted((q for q in jl(p3 / "request_ledger.jsonl") if q["workflow_id"] == wid), key=lambda q: q["t_start"])
        for a, b in itertools.pairwise(qs):
            loop_n += 1
            loop_ok += (b["cached_tokens"] or 0) >= 0.9 * a["input_tokens"]
    fan_ok = fan_n = 0
    for name in ("B00_V_T2k4_s900", "B00_P_heavy_T2k4_s901"):
        led = jl(RAW / name / "request_ledger.jsonl")
        plan = {q["workflow_id"]: q["input_tokens"] for q in led if q["role"] == "planner"}
        for q in led:
            if q["role"] == "executor":
                fan_n += 1
                fan_ok += (q["cached_tokens"] or 0) >= 0.8 * plan[q["workflow_id"]]
    checks["V-cache"] = {"pass": loop_n > 0 and fan_n > 0 and loop_ok / loop_n >= 0.9 and fan_ok / fan_n >= 0.9,
                         "loop_p3_rate": loop_ok / loop_n if loop_n else None,
                         "fanout_p3_rate": fan_ok / fan_n if fan_n else None}

    gate = all(v["pass"] for v in checks.values())  # cost-model validity is added below

    # pilot rules
    t1h = per_run.get("B00_P_heavy_T1_s901", {})
    e_heavy = 768 if (t1h.get("wall_s_med") or 0) > 40 else 1024
    loops = [per_run.get(f"B00_V_T3n3u_{x}_s900", {}) for x in ("P3", "P0")]
    e_loop = 256 if all(x and x["failed"] == 0 for x in loops) else 192
    k8 = per_run.get("B00_P_heavy_T2k8_s901", {})
    keep_k8 = bool(k8) and k8["failed"] == 0 and (k8.get("kv_peak_max") or 1) < 0.5
    cost = fit_cost([jl(r / "request_ledger.jsonl") for r in runs if r.name.startswith("B00_P_") and "_nat_" not in r.name])

    checks["V-cost"] = {"pass": cost.get("a") is not None and (cost.get("r2") or 0) >= 0.9, **cost}
    gate = gate and checks["V-cost"]["pass"]

    qual = {}
    for lab in ("T1", "T2k4r", "T3n2"):
        p = RAW / f"B00_P_nat_{lab}_s901"
        if (p / "meta.json").exists():
            q = evaluate_run(p)
            q.pop("rows")
            qual[lab] = q
    b05 = len(qual) == 3 and all(q["extractable"] >= 0.9 and q["adherence"]["verifier"]["parsed"] >= 0.95
                                 for q in qual.values())

    out = {"made_et": datetime.now().astimezone().isoformat(timespec="seconds"), "gate_pass": gate,
           "checks": checks, "runs": per_run,
           "rules": {"E_heavy": e_heavy, "T1_heavy_wall_med": t1h.get("wall_s_med"), "E_loop": e_loop,
                     "keep_k8": keep_k8, "k8_kv_peak": k8.get("kv_peak_max")},
           "cost_model": cost, "quality_pilot": qual, "b05_quality_gate": b05}
    TAB.mkdir(parents=True, exist_ok=True)
    (TAB / "b00.json").write_text(json.dumps(out, indent=1, default=str) + "\n")
    if gate:
        fz = {"E_heavy": e_heavy, "E_loop": e_loop, "keep_k8": keep_k8, "b05": b05,
              "cost_model": {k: cost[k] for k in ("a", "b", "c")}}
        (TAB / "freeze.json").write_text(json.dumps(fz, indent=1, sort_keys=True) + "\n")
    print(json.dumps({"gate_pass": gate, "checks": {k: v["pass"] for k, v in checks.items()},
                      "rules": out["rules"], "cost": cost, "b05": b05,
                      "quality": {k: (v["accuracy"], v["extractable"]) for k, v in qual.items()}}, indent=1))
    sys.exit(0 if gate else 1)


if __name__ == "__main__":
    main()
