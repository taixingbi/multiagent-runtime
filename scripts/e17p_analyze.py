"""E1.7-Prefix pilot analysis (docs/e1_7_prefix_protocol.md §5–7). Pure post-processing.

  uv run python scripts/e17p_analyze.py [RUN_DIR]   (default results/e1_7p/raw/pilot/P01)
  -> results/e1_7p/tables/<run>.json and results/e1_7p/figures/*.png (+ .csv)

Unit: the rep. Within a (rep, k, L) cell every strategy ran on identical Executor prompts. Contrasts are paired
per rep against A: rel = (S - A) / A. Exact two-sided sign test per cell, Holm over the 18 primary contrasts
(B, C x 9 cells). Verdict by the frozen rule: GO if some B/C cell has median rel e2e <= -5%, p_Holm < 0.05 and
median rel energy <= +2%.
"""

from __future__ import annotations

import bisect
import csv
import json
import random
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime
from math import comb
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "results/e1_7p/raw/pilot/P01"
TAB, FIG = ROOT / "results/e1_7p/tables", ROOT / "results/e1_7p/figures"
STRATS = ("A", "B", "C", "D", "X")
LC, LH = "vllm:prompt_tokens_by_source_total[local_compute]", "vllm:prompt_tokens_by_source_total[local_cache_hit]"


def gpu_series(run: Path):
    ts, pw = [], []
    p = run / "gpu.csv"
    if not p.exists():
        return ts, pw
    with p.open() as f:
        next(f)
        for row in csv.reader(f):
            try:
                ts.append(datetime.strptime(row[0].strip(), "%Y/%m/%d %H:%M:%S.%f").timestamp())
                pw.append(float(row[3]))
            except (ValueError, IndexError):
                continue
    return ts, pw


def energy(ts, pw, t0, t1) -> float | None:
    """Trapezoid-free sample-and-hold integral of power over [t0, t1] (100 ms samples)."""
    if not ts:
        return None
    i, j = bisect.bisect_left(ts, t0), bisect.bisect_right(ts, t1)
    if j - i < 2:
        return None
    e = sum(pw[n] * (ts[n + 1] - ts[n]) for n in range(i, j - 1))
    return e + pw[max(i - 1, 0)] * (ts[i] - t0) + pw[j - 1] * (t1 - ts[j - 1])


def kv_series(run: Path):
    p = run / "metrics_ts.jsonl"
    rows = [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []
    return [(r["t"], r.get("vllm:kv_cache_usage_perc")) for r in rows if r.get("vllm:kv_cache_usage_perc") is not None]


def sign_p(xs) -> float:
    pos, neg = sum(x > 0 for x in xs), sum(x < 0 for x in xs)
    n = pos + neg
    if n == 0:
        return 1.0
    return min(1.0, 2 * sum(comb(n, i) for i in range(min(pos, neg) + 1)) / 2 ** n)


def holm(ps: dict) -> dict:
    out, run = {}, 0.0
    for i, (k, p) in enumerate(sorted(ps.items(), key=lambda kv: kv[1])):
        run = max(run, min(1.0, (len(ps) - i) * p))
        out[k] = run
    return out


def boot_med(xs, n=5000) -> list[float]:
    r = random.Random(20261207)
    b = sorted(st.median(r.choice(xs) for _ in xs) for _ in range(n))
    return [b[int(0.025 * n)], b[int(0.975 * n) - 1]]


def main() -> None:
    E = [json.loads(x) for x in (RUN / "executions.jsonl").read_text().splitlines()]
    ts, pw = gpu_series(RUN)
    kv = kv_series(RUN)
    kv_t = [t for t, _ in kv]
    cell_La = {}
    for r in E:
        if r.get("lcp_aligned") is not None:
            cell_La[(r["rep"], r["k"], r["L_target"])] = (r["lcp_aligned"], r["lcp_tokens"])
    rows = []
    for r in E:
        key = (r["rep"], r["k"], r["L_target"])
        La, Lraw = cell_La[key]
        prompts, cached = r["exec_prompt_tokens"], r["exec_cached_tokens"]
        warm = r.get("warm") or {}
        warm_unc = (warm.get("prompt_tokens") or 0) - (warm.get("cached_tokens") or 0)
        exec_unc = sum(p - c for p, c in zip(prompts, cached, strict=True))
        minimal = La + sum(p - La for p in prompts)
        computed = exec_unc + warm_unc
        i, j = bisect.bisect_left(kv_t, r["t0"]), bisect.bisect_right(kv_t, r["t1"])
        rows.append({
            "rep": r["rep"], "k": r["k"], "L": r["L_target"], "L_measured": Lraw, "L_aligned": La,
            "strategy": r["strategy"], "e2e_s": r["e2e_s"], "wall_s": r["wall_s"], "exec_phase_s": r["exec_phase_s"],
            "exec_prefill_phase_s": r["exec_prefill_phase_s"], "planner_s": r["planner_s"],
            "verifier_s": r["verifier_s"], "orchestration_s": r["orchestration_s"],
            "ttft_ms_mean": st.mean(r["exec_ttft_ms"]), "ttft_ms_max": max(r["exec_ttft_ms"]),
            "exec_prompt": sum(prompts), "exec_cached": sum(cached), "exec_uncached": exec_unc,
            "hit_rate": sum(cached) / sum(prompts), "prefill_computed": computed, "prefill_minimal": minimal,
            "redundant": computed - minimal, "redundant_frac": (computed - minimal) / max((r["k"] - 1) * La, 1),
            "warm_s": (warm.get("t_end", 0) - warm.get("t_start", 0)) if warm else 0.0,
            "tokenize_s": r.get("tokenize_s", 0.0), "gate_wait_s": r.get("gate_wait_s"),
            "decode_tok_s": r["exec_output_tokens"] / r["exec_requests_s"],
            "srv_local_compute": r["server"].get(LC), "srv_cache_hit": r["server"].get(LH),
            "srv_prefill_time_s": r["server"].get("vllm:request_prefill_time_seconds_sum"),
            "preemptions": r["server"].get("vllm:num_preemptions_total"),
            "energy_j": energy(ts, pw, r["t0"], r["t1"]),
            "kv_peak": max((v for _, v in kv[i:j]), default=None),
            "order_pos": r["order_pos"], "msgs_sha": r["exec_msgs_sha"], "status": r["status"]})
    # integrity
    ident = defaultdict(set)
    for x in rows:
        ident[(x["rep"], x["k"], x["L"])].add(x["msgs_sha"])
    integ = {"n_exec": len(rows), "failed": sum(x["status"] != "ok" for x in rows),
             "cells_identical_prompts": sum(len(v) == 1 for v in ident.values()), "cells": len(ident),
             "X_zero_cached": all(x["exec_cached"] == 0 for x in rows if x["strategy"] == "X"),
             "CD_full_prefix": all(min(r["exec_cached_tokens"]) >= r["lcp_aligned"] - 16
                                   for r in E if r["strategy"] in ("C", "D")),
             "preemptions": sum(x["preemptions"] or 0 for x in rows),
             "L_abs_err_max": {L: max(abs(x["L_measured"] - L) for x in rows if x["L"] == L) for L in sorted({x["L"] for x in rows})}}
    # server vs client reconciliation (client cached incl. planner/verifier/warm from the ledger)
    led = defaultdict(int)
    for q in map(json.loads, (RUN / "request_ledger.jsonl").read_text().splitlines()):
        led[q["exec_id"]] += q["cached_tokens"] or 0
    rec_err = []
    for r in E:
        cli = led[r["exec_id"]] + ((r.get("warm") or {}).get("cached_tokens") or 0)
        srv = r["server"].get(LH)
        rec_err.append(abs(srv - cli) / max(cli, 1) if srv is not None else None)
    integ["recon_max_rel_err"] = max(e for e in rec_err if e is not None)
    # per-cell summaries and paired contrasts
    by = defaultdict(dict)
    for x in rows:
        by[(x["k"], x["L"], x["rep"])][x["strategy"]] = x
    cells = sorted({(k, L) for k, L, _ in by})
    summ, contrasts, ps = {}, {}, {}
    metrics = ("e2e_s", "exec_phase_s", "exec_prefill_phase_s", "ttft_ms_mean", "hit_rate", "redundant",
               "redundant_frac", "prefill_computed", "energy_j", "decode_tok_s", "kv_peak", "warm_s", "tokenize_s",
               "gate_wait_s", "orchestration_s")
    for k, L in cells:
        reps = [by[(k, L, r)] for r in sorted({r for kk, LL, r in by if (kk, LL) == (k, L)})]
        cs = f"k{k}_L{L}"
        summ[cs] = {s: {m: st.median([d[s][m] for d in reps if s in d and d[s][m] is not None])
                        if any(s in d and d[s][m] is not None for d in reps) else None for m in metrics}
                    for s in STRATS}
        contrasts[cs] = {}
        for s in ("B", "C", "D", "X"):
            de = [(d[s]["e2e_s"] - d["A"]["e2e_s"]) / d["A"]["e2e_s"] for d in reps if s in d and "A" in d]
            dn = [(d[s]["energy_j"] - d["A"]["energy_j"]) / d["A"]["energy_j"] for d in reps
                  if s in d and "A" in d and d[s]["energy_j"] and d["A"]["energy_j"]]
            dx = [d[s]["exec_phase_s"] - d["A"]["exec_phase_s"] for d in reps if s in d and "A" in d]
            contrasts[cs][s] = {"n": len(de), "rel_e2e_median": st.median(de), "rel_e2e_ci95": boot_med(de),
                                "rel_e2e_min_max": [min(de), max(de)], "sign_p": sign_p(de),
                                "wins": sum(x < 0 for x in de),
                                "rel_energy_median": st.median(dn) if dn else None,
                                "exec_phase_diff_ms_median": 1000 * st.median(dx)}
            if s in ("B", "C"):
                ps[f"{cs}:{s}"] = contrasts[cs][s]["sign_p"]
    ph = holm(ps)
    go = []
    for key, p in ph.items():
        cs, s = key.split(":")
        c = contrasts[cs][s]
        c["p_holm"] = p
        if c["rel_e2e_median"] <= -0.05 and p < 0.05 and (c["rel_energy_median"] is None or c["rel_energy_median"] <= 0.02):
            go.append(key)
    mech = {cs: {"A_redundant_frac_median": summ[cs]["A"]["redundant_frac"],
                 "X_redundant_frac_median": summ[cs]["X"]["redundant_frac"]} for cs in summ}
    dedup = all(v["A_redundant_frac_median"] <= 0.05 and v["X_redundant_frac_median"] >= 0.5 for v in mech.values())
    # energy data-quality check: nvidia-smi power.draw is ~1 s averaged and updates ~every 0.5 s, so a short
    # execution right after an idle gap reads low. Mean power by position in the shuffled strategy order:
    pos = defaultdict(list)
    for x in rows:
        if x["energy_j"]:
            pos[x["order_pos"]].append(x["energy_j"] / x["wall_s"])
    integ["mean_power_w_by_order_pos"] = {p: round(st.median(v), 1) for p, v in sorted(pos.items())}
    out = {"run": RUN.name, "integrity": integ, "summary": summ, "contrasts": contrasts, "go_cells": go,
           "verdict": "GO" if go else "NO-GO", "mechanism": mech, "vllm_already_dedups": dedup}
    TAB.mkdir(parents=True, exist_ok=True)
    (TAB / f"{RUN.name}.json").write_text(json.dumps(out, indent=1) + "\n")
    with (TAB / f"{RUN.name}_executions.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    figures(summ, contrasts, cells)
    print(json.dumps({"verdict": out["verdict"], "go_cells": go, "vllm_already_dedups": dedup, "integrity": integ},
                     indent=1))


def figures(summ, contrasts, cells) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    FIG.mkdir(parents=True, exist_ok=True)
    col = {"A": "#4e79a7", "B": "#f28e2b", "C": "#59a14f", "D": "#9c9c9c", "X": "#e15759"}
    ks, Ls = sorted({k for k, _ in cells}), sorted({L for _, L in cells})
    specs = [("prefill_computed", "Executor-phase prompt tokens computed\n(incl. warm-up; median)", "fig1_prefill_cost"),
             ("hit_rate", "Executor prefix-cache hit rate (median)", "fig2_hit_rate"),
             ("e2e_s", "End-to-end workflow latency, s (median)", "fig3_e2e")]
    for m, ylab, name in specs:
        fig, axs = plt.subplots(1, len(ks), figsize=(4 * len(ks), 3.4), sharey=(m == "hit_rate"))
        rows = []
        for ax, k in zip(axs if len(ks) > 1 else [axs], ks, strict=True):
            w = 0.16
            for si, s in enumerate(STRATS):
                ys = [summ[f"k{k}_L{L}"][s][m] for L in Ls]
                ax.bar([i + (si - 2) * w for i in range(len(Ls))], ys, w, label=s, color=col[s],
                       edgecolor="white", linewidth=0.8)
                rows += [{"k": k, "L": L, "strategy": s, m: y} for L, y in zip(Ls, ys, strict=True)]
            ax.set_xticks(range(len(Ls)), [f"L={L}" for L in Ls])
            ax.set_title(f"fan-out k = {k}", fontsize=10)
            ax.spines[["top", "right"]].set_visible(False)
            ax.grid(axis="y", color="#e5e5e5", linewidth=0.6)
            ax.set_axisbelow(True)
        (axs[0] if len(ks) > 1 else axs).set_ylabel(ylab, fontsize=9)
        handles = [plt.Rectangle((0, 0), 1, 1, color=col[s]) for s in STRATS]
        fig.legend(handles, ["A direct", "B seq. warm-up", "C precompute", "D warm bound (diag.)",
                             "X no sharing (diag.)"], loc="lower center", ncol=5, fontsize=8, frameon=False)
        fig.tight_layout(rect=(0, 0.08, 1, 1))
        fig.savefig(FIG / f"{name}.png", dpi=150)
        plt.close(fig)
        with (FIG / f"{name}.csv").open("w", newline="") as f:
            wr = csv.DictWriter(f, fieldnames=list(rows[0]))
            wr.writeheader()
            wr.writerows(rows)
    # paired relative e2e difference vs A with CI
    fig, ax = plt.subplots(figsize=(9, 3.6))
    rows = []
    for xs, (k, L) in enumerate(cells):
        cs = f"k{k}_L{L}"
        for si, s in enumerate(("B", "C", "D", "X")):
            c = contrasts[cs][s]
            x = xs + (si - 1.5) * 0.18
            ax.errorbar(x, 100 * c["rel_e2e_median"], yerr=[[100 * (c["rel_e2e_median"] - c["rel_e2e_ci95"][0])],
                                                            [100 * (c["rel_e2e_ci95"][1] - c["rel_e2e_median"])]],
                        fmt="o", ms=4, color=col[s], elinewidth=1.2, capsize=2)
            rows.append({"cell": cs, "strategy": s, "rel_e2e_median_pct": 100 * c["rel_e2e_median"],
                         "ci_lo_pct": 100 * c["rel_e2e_ci95"][0], "ci_hi_pct": 100 * c["rel_e2e_ci95"][1]})
    ax.axhline(0, color="#444", linewidth=0.8)
    ax.axhline(-5, color="#999", linewidth=0.8, linestyle="--")
    ax.set_xticks(range(len(cells)), [f"k{k}\nL{L}" for k, L in cells], fontsize=8)
    ax.set_ylabel("e2e vs A, % (median, 95% CI)", fontsize=9)
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", color="#e5e5e5", linewidth=0.6)
    handles = [plt.Line2D([], [], marker="o", ls="", color=col[s]) for s in ("B", "C", "D", "X")]
    ax.legend(handles, ["B seq. warm-up", "C precompute", "D warm bound (diag.)", "X no sharing (diag.)"],
              fontsize=8, frameon=False, ncol=4, loc="upper left")
    ax.text(len(cells) - 0.5, -5, "GO threshold −5%", fontsize=7, color="#777", ha="right", va="bottom")
    fig.tight_layout()
    fig.savefig(FIG / "fig4_e2e_paired_vs_A.png", dpi=150)
    plt.close(fig)
    with (FIG / "fig4_e2e_paired_vs_A.csv").open("w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=list(rows[0]))
        wr.writeheader()
        wr.writerows(rows)


if __name__ == "__main__":
    main()
