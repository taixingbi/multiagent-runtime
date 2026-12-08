"""E2 analysis (protocol §8, Amendment 1 §12). Local only: natural answers are scored here; gold never leaves the Mac.

  python scripts/e2_analyze.py            # tables -> results/e2/tables/, figures -> results/e2/figures/

Per workflow: wall, per-GPU uncached / busy, server local_compute per GPU, active and total board energy.
Per cell x placement: paired ratios vs B1-G1 (median of per-task ratios, bootstrap 95% CI over tasks), redundant
prefill, executor-phase split benefit, SLO attainment, latency-energy Pareto set. Hypotheses H1-H8, X1, the
decode-split bound (12.3), the amended dynamic-placement gate (12.2), and the planning-model check.
"""

from __future__ import annotations

import csv
import json
import random
import statistics as st
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from e1.evaluate import load_references, score
from e2.cells import CELLS
from e16.answers import final_answer

ET = ZoneInfo("America/New_York")
RAW, TAB, FIG = ROOT / "results/e2/raw/main", ROOT / "results/e2/tables", ROOT / "results/e2/figures"
LC = "vllm:prompt_tokens_by_source_total[local_compute]"
REF_ALIAS = {"T2k4_heavy_L2048_warmG1": "T2k4_heavy_L2048_warmboth"}  # B1 uses only GPU 1 (protocol §5 M5)


def boot(xs: list[float], n: int = 10000, seed: int = 7) -> tuple[float, float]:
    if len(xs) < 2:
        return (xs[0], xs[0]) if xs else (float("nan"), float("nan"))
    r = random.Random(seed)
    ms = sorted(st.median(r.choices(xs, k=len(xs))) for _ in range(n))
    return ms[int(0.025 * n)], ms[int(0.975 * n) - 1]


def load_power() -> dict[int, list[tuple[float, float]]]:
    """GPU board power samples (epoch, W): GPU 1 from every run's gpu1.csv, GPU 2 from per-block node-2 files."""
    out = {1: [], 2: []}

    def rd(p: Path, g: int):
        with p.open() as f:
            for row in csv.reader(f):
                if not row or row[0].startswith("timestamp"):
                    continue
                try:
                    t = datetime.strptime(row[0].strip(), "%Y/%m/%d %H:%M:%S.%f").replace(tzinfo=ET).timestamp()
                    out[g].append((t, float(row[3])))
                except (ValueError, IndexError):
                    continue

    for p in RAW.glob("*/gpu1.csv"):
        rd(p, 1)
    for p in (ROOT / "results/e2/raw/_gpu2").glob("M*.csv"):
        rd(p, 2)
    for v in out.values():
        v.sort()
    return out


def energy(samples: list[tuple[float, float]], ivs: list[tuple[float, float]]) -> float | None:
    """Joules over the union of intervals: sum of power x sample spacing for samples inside."""
    if not samples or not ivs:
        return 0.0 if not ivs else None
    import bisect
    ts = [s[0] for s in samples]
    e = 0.0
    for a, b in ivs:
        i, j = bisect.bisect_left(ts, a), bisect.bisect_right(ts, b)
        for k in range(i, j):
            dt = (ts[k + 1] - ts[k]) if k + 1 < len(ts) else 0.1
            e += samples[k][1] * min(dt, 0.2)
    return e


def union(ivs: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out: list[list[float]] = []
    for a, b in sorted(ivs):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def load() -> tuple[list[dict], dict[str, list[dict]]]:
    wfs, led = [], {}
    for d in sorted(RAW.glob("M*")):
        if not (d / "workflows.jsonl").exists():
            continue
        wfs += [json.loads(x) for x in (d / "workflows.jsonl").read_text().splitlines()]
        for x in (d / "request_ledger.jsonl").read_text().splitlines():
            r = json.loads(x)
            led.setdefault(r["workflow_id"], []).append(r)
    return wfs, led


def enrich(wfs: list[dict], led: dict[str, list[dict]], pw) -> None:
    refs = load_references(ROOT / "data/e1/references.jsonl")
    for w in wfs:
        L = led.get(w["workflow_id"], [])
        w["uncached_total"] = sum(v["uncached"] for v in w["per_gpu"].values()) if w.get("per_gpu") else None
        w["server_compute"] = sum((w["server"][g].get(LC) or 0) for g in ("1", "2"))
        ivs = {g: union([(x["t_start"], x["t_end"]) for x in L if x["gpu"] == g]) for g in (1, 2)}
        w["busy_gpu_s"] = sum(b - a for g in ivs for a, b in ivs[g])
        ea = [energy(pw[g], ivs[g]) for g in (1, 2)]
        w["energy_active_j"] = None if None in ea else sum(ea)
        et = [energy(pw[g], [(w["t0"], w["t1"])]) for g in (1, 2)] if w.get("t0") else [None]
        w["energy_total_j"] = None if None in et else sum(et)
        ex = [x for x in L if x["role"] == "executor" and x["round"] == 1]
        w["exec_phase_s"] = (max(x["t_end"] for x in ex) - min(x["t_start"] for x in ex)) if len(ex) > 1 else None
        steps = [(x["t_end"] - x["t_first"]) / (x["output_tokens"] - 1) * 1000 for x in ex
                 if x.get("t_first") and (x["output_tokens"] or 0) > 8]
        w["exec_step_ms"] = st.median(steps) if steps else None
        if w.get("nodes"):
            ans, term = final_answer(w["nodes"])
            g = refs.get(w["task_id"])
            s = score(g["domain"], ans, g["answer"]) if g else {"correct": False, "f1": 0.0}
            w |= {"answer_term": term, "correct": bool(s["correct"]), "f1": s.get("f1", 0.0)}


def cell_tables(wfs: list[dict]) -> list[dict]:
    ok = [w for w in wfs if w["status"] == "ok"]
    idx = {(w["cell"], w["placement"], w["seed"], w["task_index"]): w for w in ok}
    rows = []
    for c in CELLS:
        refc = REF_ALIAS.get(c.name, c.name)
        b1 = [w for w in ok if w["cell"] == refc and w["placement"] == "B1G1"]
        b1_med = st.median(w["wall_s"] for w in b1) if b1 else None
        for pl in c.placements:
            ws = [w for w in ok if w["cell"] == c.name and w["placement"] == pl]
            if not ws:
                continue
            pairs = [(w, idx.get((refc, "B1G1", w["seed"], w["task_index"]))) for w in ws]
            pairs = [(w, r) for w, r in pairs if r]
            rat = [w["wall_s"] / r["wall_s"] for w, r in pairs]
            red = [w["uncached_total"] - r["uncached_total"] for w, r in pairs]
            busy = [w["busy_gpu_s"] / r["busy_gpu_s"] for w, r in pairs]
            ea = [w["energy_active_j"] / r["energy_active_j"] for w, r in pairs
                  if w["energy_active_j"] and r["energy_active_j"]]
            et = [w["energy_total_j"] / r["energy_total_j"] for w, r in pairs
                  if w["energy_total_j"] and r["energy_total_j"]]
            exr = [w["exec_phase_s"] / r["exec_phase_s"] for w, r in pairs if w["exec_phase_s"] and r["exec_phase_s"]]
            walls = sorted(w["wall_s"] for w in ws)
            row = {"block": c.block, "cell": c.name, "placement": pl, "n": len(ws), "n_failed": sum(
                1 for w in wfs if w["cell"] == c.name and w["placement"] == pl and w["status"] != "ok"),
                   "wall_med_s": st.median(walls), "wall_p90_s": walls[min(len(walls) - 1, int(0.9 * len(walls)))],
                   "ratio_vs_b1": st.median(rat) if rat else None, "ratio_ci": boot(rat) if rat else None,
                   "ratio_seed": {s: st.median([w["wall_s"] / r["wall_s"] for w, r in pairs if w["seed"] == s])
                                  for s in sorted({w["seed"] for w, _ in pairs})} if rat else None,
                   "redundant_prefill_med": st.median(red) if red else None,
                   "uncached_med": st.median(w["uncached_total"] for w in ws),
                   "server_compute_med": st.median(w["server_compute"] for w in ws),
                   "busy_gpu_s_med": st.median(w["busy_gpu_s"] for w in ws),
                   "busy_ratio": st.median(busy) if busy else None,
                   "energy_active_j_med": st.median([w["energy_active_j"] for w in ws if w["energy_active_j"]] or [0]),
                   "energy_total_j_med": st.median([w["energy_total_j"] for w in ws if w["energy_total_j"]] or [0]),
                   "energy_active_ratio": st.median(ea) if ea else None,
                   "energy_active_ratio_ci": boot(ea) if ea else None,
                   "energy_total_ratio": st.median(et) if et else None,
                   "exec_phase_ratio": st.median(exr) if exr else None,
                   "exec_phase_ratio_ci": boot(exr) if exr else None,
                   "exec_step_ms_med": st.median([w["exec_step_ms"] for w in ws if w["exec_step_ms"]] or [0]),
                   "orchestration_ms_med": 1000 * st.median(w["orchestration_s"] for w in ws),
                   "slo_tight": (sum(w["wall_s"] <= 0.9 * b1_med for w in ws) / len(ws)) if b1_med else None,
                   "slo_base": (sum(w["wall_s"] <= 1.0 * b1_med for w in ws) / len(ws)) if b1_med else None}
            if c.natural:
                row |= {"accuracy": sum(w.get("correct", False) for w in ws) / len(ws),
                        "f1_mean": st.mean(w.get("f1", 0.0) for w in ws),
                        "completed": sum(w.get("answer_term") == "completed" for w in ws) / len(ws)}
            rows.append(row)
    # Pareto per cell on (median wall, median active energy)
    for c in CELLS:
        rs = [r for r in rows if r["cell"] == c.name]
        for r in rs:
            r["pareto"] = not any((o["wall_med_s"] <= r["wall_med_s"] and o["energy_active_j_med"] <= r[
                "energy_active_j_med"]) and (o["wall_med_s"] < r["wall_med_s"] or o["energy_active_j_med"] < r[
                    "energy_active_j_med"]) for o in rs if o is not r)
    return rows


def verdict(r: dict) -> str:
    if r["ratio_vs_b1"] is None:
        return "reference"
    lo, hi = r["ratio_ci"]
    if r["ratio_vs_b1"] <= 0.90 and hi < 0.95:
        return "multi-GPU beneficial"
    if lo > 1.0 or (abs(r["ratio_vs_b1"] - 1) <= 0.03 and (r["busy_ratio"] or 1) > 1):
        return "co-location preferred"
    return "unresolved"


def hypotheses(rows: list[dict], wfs: list[dict]) -> dict:
    R = {(r["cell"], r["placement"]): r for r in rows}
    g = lambda c, p: R.get((c, p))
    H = {}
    serial = [g("T1_light", "B2"), g("T3n4_light", "B2"), g("T1_light_L2048", "B2")]
    serial = [x for x in serial if x]
    H["H1"] = {"cells": {x["cell"]: (round(x["ratio_vs_b1"], 4), x["ratio_ci"]) for x in serial},
               "supported": bool(serial) and all(x["ratio_vs_b1"] > 1 and x["ratio_ci"][0] > 1 for x in serial)}
    dec = [g(c, "B3") for c in ("T2k2_heavy", "T2k4_heavy", "T2k8_heavy", "T2k4_light", "T4k4n2_heavy")]
    dec = [x for x in dec if x]
    H["H2"] = {"cells": {x["cell"]: (round(x["ratio_vs_b1"], 4), x["ratio_ci"]) for x in dec},
               "supported": bool(dec) and all(x["ratio_ci"][0] > 0.97 for x in dec),
               "refuted": any(x["ratio_vs_b1"] <= 0.95 and x["ratio_ci"][1] < 0.97 for x in dec)}
    multi = [r for r in rows if r["placement"] in ("B2", "B3") and r["energy_active_ratio"] is not None]
    H["H3"] = {"share_cells_active_energy_up": (sum(1 for r in multi if r["energy_active_ratio_ci"][0] > 1.0)
                                                / len(multi)) if multi else None,
               "n_cells": len(multi),
               "busy_ratio_range": (min(r["busy_ratio"] for r in multi), max(r["busy_ratio"] for r in multi))
               if multi else None}
    H["H3"]["supported"] = (H["H3"]["share_cells_active_energy_up"] or 0) >= 0.9
    k4, k8 = g("MRk4_prefill", "B3"), g("MRk8_prefill", "B3")
    H["H4"] = {"k4": (k4["ratio_vs_b1"], k4["ratio_ci"]) if k4 else None,
               "k8": (k8["ratio_vs_b1"], k8["ratio_ci"]) if k8 else None,
               "supported": bool(k4 and k8 and k8["ratio_vs_b1"] <= 0.90 and k8["ratio_ci"][1] < 0.90
                                 and k4["ratio_vs_b1"] <= 0.95 and k4["ratio_ci"][1] < 0.95)}
    imb = [g("T2k4_skewed", "B3"), g("T2k4_straggler", "B3"), g("T2k4_skewed", "B2"), g("T2k4_straggler", "B2")]
    imb = [x for x in imb if x]
    H["H6"] = {"cells": {f'{x["cell"]}/{x["placement"]}': (round(x["ratio_vs_b1"], 4), x["ratio_ci"]) for x in imb},
               "supported": bool(imb) and all(x["ratio_ci"][0] > 0.97 for x in imb)}
    wb, wg = g("T2k4_heavy_L2048_warmboth", "B3"), g("T2k4_heavy_L2048_warmG1", "B3")
    if wb and wg:
        pairs = {}
        for w in wfs:
            if w["status"] == "ok" and w["placement"] == "B3" and w["cell"] in (wb["cell"], wg["cell"]):
                pairs.setdefault((w["seed"], w["task_index"]), {})[w["cell"]] = w["wall_s"]
        ref = {(w["seed"], w["task_index"]): w["wall_s"] for w in wfs
               if w["status"] == "ok" and w["cell"] == wb["cell"] and w["placement"] == "B1G1"}
        diff = [(v[wg["cell"]] - v[wb["cell"]]) / ref[k] for k, v in pairs.items() if len(v) == 2 and k in ref]
        H["H7"] = {"warmG1_minus_warmboth_ratio": st.median(diff) if diff else None,
                   "ci": boot(diff) if diff else None,
                   "supported": bool(diff) and st.median(diff) >= 0.02 and boot(diff)[0] > 0}
    b3b2 = []
    for c in CELLS:
        a, b = g(c.name, "B3"), g(c.name, "B2")
        if a and b:
            b3b2.append((c.name, a["wall_med_s"] / b["wall_med_s"]))
        elif b and c.topo in ("T1", "T3") and g(c.name, "B1G1"):
            b3b2.append((c.name, g(c.name, "B1G1")["wall_med_s"] / b["wall_med_s"]))
    H["H8"] = {"b3_over_b2": dict(b3b2), "supported": bool(b3b2) and all(v <= 1.01 for _, v in b3b2)}
    x1 = g("T2k16_light", "B3")
    H["X1"] = {"ratio": (x1["ratio_vs_b1"], x1["ratio_ci"]) if x1 else None}
    return H


def redundant_model(rows: list[dict]) -> dict:
    pred = {(r["cell"], r["placement"]): r for r in json.loads(
        (ROOT / "results/e2/planning/budget_model_v01.json").read_text())["rows"]}
    out, errs = [], []
    for r in rows:
        p = pred.get((r["cell"], r["placement"]))
        b = pred.get((REF_ALIAS.get(r["cell"], r["cell"]), "B1G1"))
        if not p or not b or r["redundant_prefill_med"] is None or r["placement"].startswith("B1"):
            continue
        pr = (p["uncached_g1"] + p["uncached_g2"]) - (b["uncached_g1"] + b["uncached_g2"])
        m = r["redundant_prefill_med"]
        out.append({"cell": r["cell"], "placement": r["placement"], "measured": m, "predicted": pr,
                    "pred_ratio": p["pred_ratio_vs_B1"], "meas_ratio": r["ratio_vs_b1"]})
        if pr > 0:
            errs.append(abs(m / pr - 1))
    return {"rows": out, "median_abs_rel_err": st.median(errs) if errs else None,
            "H5_supported": bool(errs) and st.median(errs) <= 0.10}


def gate(rows: list[dict]) -> dict:
    pred = {(r["cell"], r["placement"]): r["pred_ratio_vs_B1"] for r in json.loads(
        (ROOT / "results/e2/planning/budget_model_v01.json").read_text())["rows"]}
    cells, opp, colo, oracle, sel = [], [], [], 0.0, 0.0
    for c in CELLS:
        rs = {r["placement"]: r for r in rows if r["cell"] == c.name}
        b1 = rs.get("B1G1")
        if not b1:
            continue
        multi = [r for p, r in rs.items() if p in ("B2", "B3")]
        if not multi:
            continue
        best = min(multi, key=lambda r: r["wall_med_s"])
        meaningful = (best["ratio_vs_b1"] <= 0.90 and best["ratio_ci"][1] < 0.95) or (
            (best["slo_tight"] or 0) - (b1["slo_tight"] or 0) >= 0.25)
        pref_colo = all(verdict(r) == "co-location preferred" for r in multi)
        gain = max(0.0, b1["wall_med_s"] - min(b1["wall_med_s"], best["wall_med_s"]))
        pick = "B3" if pred.get((c.name, "B3"), 1.0) < 0.97 and "B3" in rs else "B1G1"
        sgain = max(0.0, b1["wall_med_s"] - rs[pick]["wall_med_s"])
        oracle += gain
        sel += sgain
        cells.append({"cell": c.name, "best_multi": best["placement"], "best_ratio": best["ratio_vs_b1"],
                      "meaningful_latency_gain": meaningful, "colocation_preferred": pref_colo,
                      "selector_pick": pick, "oracle_gain_s": gain, "selector_gain_s": sgain,
                      "best_energy_active_ratio": best["energy_active_ratio"],
                      "j_per_s_saved": ((best["energy_active_j_med"] - b1["energy_active_j_med"]) / gain)
                      if gain > 0 else None})
        (opp if meaningful else []).append(c.name)
        (colo if pref_colo else []).append(c.name)
    capture = sel / oracle if oracle > 0 else None
    c1 = bool(opp) and bool(colo)
    c2 = capture is not None and capture < 0.90
    dec = "GO" if (c1 and c2) else ("NO-GO (static selector suffices)" if c1 else "NO-GO")
    return {"cells": cells, "opportunity_cells": opp, "colocation_cells": colo, "oracle_gain_s": oracle,
            "selector_gain_s": sel, "selector_capture": capture, "criterion1": c1, "criterion2": c2, "decision": dec}


def figures(rows: list[dict], wfs: list[dict], v01: dict | None) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    FIG.mkdir(parents=True, exist_ok=True)
    col = {"B1G2": "#7f7f7f", "B2": "#d62728", "B3": "#1f77b4"}
    rr = [r for r in rows if r["ratio_vs_b1"] is not None and r["placement"] != "B1G1"]
    fig, ax = plt.subplots(figsize=(9, 0.32 * len(rr) + 1.2))
    for i, r in enumerate(rr):
        lo, hi = r["ratio_ci"]
        ax.errorbar(r["ratio_vs_b1"], i, xerr=[[r["ratio_vs_b1"] - lo], [hi - r["ratio_vs_b1"]]], fmt="o",
                    color=col.get(r["placement"], "k"), ms=4)
    ax.set_yticks(range(len(rr)), [f'{r["cell"]} · {r["placement"]}' for r in rr], fontsize=7)
    ax.axvline(1, color="k", lw=0.8)
    ax.axvspan(0.7, 0.9, color="#1f77b4", alpha=0.06)
    ax.set_xlim(0.7, 1.1)
    ax.set_xlabel("workflow wall / B1-G1 (median of paired ratios, 95% CI)")
    ax.set_title("E2: placement vs single-GPU co-location (blue band: ≥10% faster)")
    ax.invert_yaxis()
    fig.tight_layout()
    fig.savefig(FIG / "fig1_wall_ratio.png", dpi=150)
    plt.close(fig)
    # fig2 latency-energy plane for multi-placement cells
    multi = [c.name for c in CELLS if sum(1 for r in rows if r["cell"] == c.name) >= 3]
    key = ("MRk4_prefill", "MRk8_prefill", "T2k4_heavy_L2048_warmboth", "T2k4p_natural")
    cs = [c for c in key if c in multi] + [c for c in multi if c not in key]
    cs = cs[:9]
    fig, axs = plt.subplots(3, 3, figsize=(11, 9))
    for ax, cn in zip(axs.flat, cs, strict=False):
        for r in [x for x in rows if x["cell"] == cn]:
            ax.scatter(r["wall_med_s"], r["energy_active_j_med"] / 1000, color=col.get(r["placement"], "#2ca02c"),
                       marker="*" if r["pareto"] else "o", s=70)
            ax.annotate(r["placement"], (r["wall_med_s"], r["energy_active_j_med"] / 1000), fontsize=7)
        ax.set_title(cn, fontsize=8)
        ax.set_xlabel("median wall (s)", fontsize=7)
        ax.set_ylabel("active energy (kJ)", fontsize=7)
    fig.suptitle("Latency–energy per placement (★ = Pareto-optimal; green = B1-G1)")
    fig.tight_layout()
    fig.savefig(FIG / "fig2_latency_energy.png", dpi=150)
    plt.close(fig)
    if v01:
        fig, ax = plt.subplots(figsize=(5, 3.5))
        for g, m in (("1", "o"), ("2", "s")):
            d = v01["decode"][g]
            bs = sorted(int(b) for b in d)
            ax.plot(bs, [d[str(b)]["s"] for b in bs], marker=m, label=f"GPU {g}")
        ax.plot([1, 2, 4, 8], [1, 1.0, 1.017, 1.053], "k--", lw=0.8, label="E1.6")
        ax.set_xscale("log", base=2)
        ax.set_xlabel("decode batch b")
        ax.set_ylabel("s(b) = step(b)/step(1)")
        ax.legend()
        ax.set_title("V01: decode step slowdown")
        fig.tight_layout()
        fig.savefig(FIG / "fig3_decode_step.png", dpi=150)
        plt.close(fig)
    ex = [r for r in rows if r["placement"] == "B3" and r["exec_phase_ratio"]]
    if ex:
        fig, ax = plt.subplots(figsize=(7, 3.5))
        ax.bar(range(len(ex)), [r["exec_phase_ratio"] for r in ex], color="#1f77b4")
        ax.set_xticks(range(len(ex)), [r["cell"] for r in ex], rotation=60, ha="right", fontsize=7)
        ax.axhline(1, color="k", lw=0.8)
        ax.set_ylabel("executor phase B3 / B1-G1")
        ax.set_title("Parallel stage duration when split over two GPUs")
        fig.tight_layout()
        fig.savefig(FIG / "fig4_exec_phase.png", dpi=150)
        plt.close(fig)


def main() -> None:
    TAB.mkdir(parents=True, exist_ok=True)
    wfs, led = load()
    pw = load_power()
    enrich(wfs, led, pw)
    rows = cell_tables(wfs)
    for r in rows:
        r["verdict"] = verdict(r)
    v01p = ROOT / "results/e2/raw/val/V01/v01.json"
    v01 = json.loads(v01p.read_text()) if v01p.exists() else None
    out = {"n_workflows": len(wfs), "n_failed": sum(w["status"] != "ok" for w in wfs), "cells": rows,
           "hypotheses": hypotheses(rows, wfs), "redundant_prefill_model": redundant_model(rows), "gate": gate(rows)}
    out["hypotheses"]["H5"] = {"supported": out["redundant_prefill_model"]["H5_supported"],
                               "median_abs_rel_err": out["redundant_prefill_model"]["median_abs_rel_err"]}
    (TAB / "e2_main.json").write_text(json.dumps(out, indent=1, default=str))
    with (TAB / "e2_workflows.csv").open("w", newline="") as f:
        keys = ["cell", "block", "placement", "seed", "task_index", "order_pos", "status", "wall_s", "critical_path_s",
                "orchestration_s", "uncached_total", "server_compute", "busy_gpu_s", "energy_active_j",
                "energy_total_j", "exec_phase_s", "exec_step_ms", "correct"]
        wr = csv.DictWriter(f, keys, extrasaction="ignore")
        wr.writeheader()
        wr.writerows(wfs)
    figures(rows, wfs, v01)
    print(json.dumps({"n": out["n_workflows"], "failed": out["n_failed"], "gate": out["gate"]["decision"],
                      "H": {k: v.get("supported") for k, v in out["hypotheses"].items()}}, default=str))


if __name__ == "__main__":
    main()
