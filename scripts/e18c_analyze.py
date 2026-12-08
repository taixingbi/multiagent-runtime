"""E1.8-Context pilot analysis (docs/e1_8_context_protocol.md, Amendment 1). Post-processing only; local only
(natural answers are scored here with E1's evaluator; gold answers never leave this machine).

  uv run python scripts/e18c_analyze.py [CONTROLLED_RUN] [NATURAL_RUN]
  -> results/e1_8c/tables/pilot.json, pilot_workflows.csv, figures in results/e1_8c/figures/
"""

from __future__ import annotations

import bisect
import csv
import json
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime
from math import comb
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from e1.evaluate import load_references, score
from e16.answers import final_answer

RAW = ROOT / "results/e1_8c/raw/pilot"
CR = Path(sys.argv[1]) if len(sys.argv) > 1 else RAW / "P01C"
NR = Path(sys.argv[2]) if len(sys.argv) > 2 else RAW / "P01N"
TAB, FIG = ROOT / "results/e1_8c/tables", ROOT / "results/e1_8c/figures"
LC = "vllm:prompt_tokens_by_source_total[local_compute]"
ORDER = ["A", "A2", "D80", "D60", "C2", "B1"]
COL = {"A": "#4e79a7", "A2": "#76b7b2", "B1": "#e15759", "C2": "#f28e2b", "D80": "#59a14f", "D60": "#b07aa1"}


def jl(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def gpu(run: Path):
    ts, pw = [], []
    p = run / "gpu.csv"
    if p.exists():
        with p.open() as f:
            next(f)
            for row in csv.reader(f):
                try:
                    ts.append(datetime.strptime(row[0].strip(), "%Y/%m/%d %H:%M:%S.%f").timestamp())
                    pw.append(float(row[3]))
                except (ValueError, IndexError):
                    pass
    return ts, pw


def energy(ts, pw, t0, t1):
    i, j = bisect.bisect_left(ts, t0), bisect.bisect_right(ts, t1)
    if j - i < 2:
        return None
    return sum(pw[n] * (ts[n + 1] - ts[n]) for n in range(i, j - 1)) + pw[max(i - 1, 0)] * (ts[i] - t0) \
        + pw[j - 1] * (t1 - ts[j - 1])


def mcnemar(b: int, c: int) -> float:
    n = b + c
    return 1.0 if n == 0 else min(1.0, 2 * sum(comb(n, i) for i in range(min(b, c) + 1)) / 2 ** n)


def med(xs):
    xs = [x for x in xs if x is not None]
    return st.median(xs) if xs else None


def load(run: Path, gold=None) -> list[dict]:
    W, L = jl(run / "workflows.jsonl"), jl(run / "request_ledger.jsonl")
    ts, pw = gpu(run)
    by = defaultdict(list)
    for x in L:
        by[x["workflow_id"]].append(x)
    rows = []
    for w in W:
        led = by[w["workflow_id"]]
        ag = [x for x in led if x.get("kind") == "agent"]
        allr = [x for x in led if x.get("kind") != "probe"]
        inp = sum(x["input_tokens"] or 0 for x in allr)
        cac = sum(x["cached_tokens"] or 0 for x in allr)
        r = {k: w[k] for k in ("workflow_id", "cell", "n", "k", "strategy", "seed", "task_id", "domain", "status",
                                "e2e_s", "rounds", "completed", "overflow_at", "compress_s", "tokenize_s",
                                "peak_prompt", "retained", "order_pos")}
        r |= {"n_compressions": len(w["compressions"]), "input_tokens": inp, "cached_tokens": cac,
              "cached_frac": cac / inp if inp else None, "computed_tokens": w["server"].get(LC),
              "output_tokens": w["output_tokens"],
              "e2e_per_round": w["e2e_s"] / w["rounds"] if w["rounds"] else None,
              "energy_j": energy(ts, pw, w["t0"], w["t1"]) if ts else None,
              "exec_prompts": {x["round"]: x["prompt_tokens_local"] for x in ag
                               if x["role"] == "executor" and x["node"].count("_") <= 1},
              "after_change_uncached": [x["input_tokens"] - x["cached_tokens"] for x in ag if x.get("after_change")]}
        if gold is not None:
            g = gold[w["task_id"]]
            ans, term = final_answer(w["nodes"])
            ok = bool(score(g["domain"], ans, g["answer"])["correct"])
            r |= {"correct_lastround": ok, "correct_strict": ok and w["completed"], "termination": term}
        rows.append(r)
    return rows


def controlled(rows) -> dict:
    out = {}
    cells = sorted({r["cell"] for r in rows})
    for c in cells:
        rs = [r for r in rows if r["cell"] == c]
        strats = [s for s in ORDER if any(r["strategy"] == s for r in rs)]
        summ = {s: {m: med([r[m] for r in rs if r["strategy"] == s]) for m in
                    ("e2e_s", "rounds", "peak_prompt", "cached_frac", "computed_tokens", "compress_s", "tokenize_s",
                     "n_compressions", "energy_j", "e2e_per_round")} for s in strats}
        for s in strats:
            x = [r for r in rs if r["strategy"] == s]
            summ[s] |= {"completed": sum(r["completed"] for r in x) / len(x),
                        "retained": sum(r["retained"] for r in x) / len(x), "n": len(x)}
        seeds = sorted({r["seed"] for r in rs})
        pair = {}
        for ref in ("A2", "A"):
            for s in strats:
                if s == ref:
                    continue
                d = []
                for sd in seeds:
                    a = next((r for r in rs if r["seed"] == sd and r["strategy"] == ref), None)
                    b = next((r for r in rs if r["seed"] == sd and r["strategy"] == s), None)
                    if a and b and a["completed"] and b["completed"]:
                        d.append((b["e2e_s"] - a["e2e_s"]) / a["e2e_s"])
                pair[f"{s}_vs_{ref}"] = {"n": len(d), "rel_e2e": d, "median": med(d),
                                         "all_negative": bool(d) and all(x < 0 for x in d)}
        out[c] = {"summary": summ, "paired": pair}
    return out


def natural(rows) -> dict:
    strats = [s for s in ORDER if any(r["strategy"] == s for r in rows)]
    summ = {}
    for s in strats:
        x = [r for r in rows if r["strategy"] == s]
        summ[s] = {"n": len(x), "completed": sum(r["completed"] for r in x) / len(x),
                   "acc_strict": sum(r["correct_strict"] for r in x) / len(x),
                   "acc_lastround": sum(r["correct_lastround"] for r in x) / len(x),
                   "retained": sum(r["retained"] for r in x) / len(x),
                   "rounds_median": med([r["rounds"] for r in x]), "e2e_median": med([r["e2e_s"] for r in x]),
                   "e2e_per_round_median": med([r["e2e_per_round"] for r in x]),
                   "peak_prompt_median": med([r["peak_prompt"] for r in x]),
                   "cached_frac_median": med([r["cached_frac"] for r in x]),
                   "computed_tokens_median": med([r["computed_tokens"] for r in x]),
                   "compress_s_median": med([r["compress_s"] for r in x]),
                   "n_compressions_mean": st.mean(r["n_compressions"] for r in x),
                   "energy_median": med([r["energy_j"] for r in x]),
                   "by_domain": {d: {"completed": st.mean(r["completed"] for r in x if r["domain"] == d),
                                     "acc_strict": st.mean(r["correct_strict"] for r in x if r["domain"] == d),
                                     "rounds_median": med([r["rounds"] for r in x if r["domain"] == d])}
                                 for d in ("math", "qa")}}
    pair = {}
    tasks = sorted({r["task_id"] for r in rows})
    get = {(r["task_id"], r["strategy"]): r for r in rows}
    for ref in ("A2", "A"):
        for s in strats:
            if s == ref:
                continue
            b = sum(get[(t, s)]["correct_strict"] and not get[(t, ref)]["correct_strict"] for t in tasks)
            c = sum(get[(t, ref)]["correct_strict"] and not get[(t, s)]["correct_strict"] for t in tasks)
            both = [t for t in tasks if get[(t, s)]["completed"] and get[(t, ref)]["completed"]]
            rel = [(get[(t, s)]["e2e_s"] - get[(t, ref)]["e2e_s"]) / get[(t, ref)]["e2e_s"] for t in both]
            pair[f"{s}_vs_{ref}"] = {"only_s": b, "only_ref": c, "mcnemar_p": mcnemar(b, c),
                                     "acc_diff_strict": summ[s]["acc_strict"] - summ[ref]["acc_strict"],
                                     "n_both_complete": len(both), "rel_e2e_median_both_complete": med(rel)}
    return {"summary": summ, "paired": pair}


def verdict(C: dict, N: dict) -> dict:
    eff, cap = [], []
    nat = N.get("summary", {})
    for c, v in C.items():
        sm = v["summary"]
        for s in ("B1", "C2", "D80", "D60"):
            p = v["paired"].get(f"{s}_vs_A2")
            if not p or sm.get("A2", {}).get("completed", 0) < 1 or not p["n"]:
                continue
            ok = (p["median"] <= -0.05 and p["all_negative"] and sm[s]["retained"] >= sm["A2"]["retained"] - 0.10
                  and (s not in nat or nat[s]["acc_strict"] >= nat["A2"]["acc_strict"] - 0.05))
            if ok:
                eff.append(f"{c}:{s}")
    if nat:
        for s in ("B1", "C2", "D80", "D60"):
            if s in nat and nat["A2"]["completed"] < 0.90 and nat[s]["completed"] >= 0.98 \
                    and nat[s]["acc_strict"] >= nat["A2"]["acc_strict"] + 0.05:
                cap.append(s)
    vsA = []
    if nat:
        for s in ("A2", "B1", "C2", "D80", "D60"):
            if s in nat and nat["A"]["completed"] < 0.90 and nat[s]["completed"] >= 0.98 \
                    and nat[s]["acc_strict"] >= nat["A"]["acc_strict"] + 0.05:
                vsA.append(s)
    # H4: D vs C2 on comparable controlled cells
    h4 = {}
    for d in ("D80", "D60"):
        wins = [c for c, v in C.items() if d in v["summary"] and "C2" in v["summary"]
                and v["summary"][d]["e2e_s"] <= 0.98 * v["summary"]["C2"]["e2e_s"]
                and v["summary"][d]["retained"] >= v["summary"]["C2"]["retained"]]
        h4[d] = {"cells_won": wins, "comparable": [c for c, v in C.items() if d in v["summary"] and "C2" in v["summary"]]}
    go = bool(eff or cap)
    return {"efficiency_go": eff, "capacity_go_vs_A2": cap, "capacity_rule_vs_A_reported": vsA, "H4": h4,
            "verdict": "GO" if go else "NO-GO"}


def figures(crow, nrow, C, N) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    FIG.mkdir(parents=True, exist_ok=True)

    def style(ax):
        ax.spines[["top", "right"]].set_visible(False)
        ax.grid(color="#e8e8e8", linewidth=0.6)
        ax.set_axisbelow(True)

    # 1 context growth vs round
    fig, axs = plt.subplots(1, 3, figsize=(13, 3.6))
    data = []
    for ax, (title, rows) in zip(axs, [("controlled, high growth (n = 8)", [r for r in crow if r["cell"] == "loop_hi_n8"]),
                                         ("controlled, low growth (n = 8)", [r for r in crow if r["cell"] == "loop_lo_n8"]),
                                         ("natural (n = 8)", nrow)], strict=True):
        for s in ORDER:
            x = [r for r in rows if r["strategy"] == s]
            if not x:
                continue
            rs = sorted({k for r in x for k in r["exec_prompts"]})
            ys = [med([r["exec_prompts"].get(k) for r in x]) for k in rs]
            ax.plot(rs, ys, marker="o", ms=3.5, lw=2, color=COL[s], label=s)
            data += [{"panel": title, "strategy": s, "round": k, "executor_prompt_tokens": y} for k, y in zip(rs, ys, strict=True)]
        ax.axhline(4096, color="#999", ls="--", lw=0.8)
        ax.set_title(title, fontsize=9)
        ax.set_xlabel("loop round", fontsize=9)
        style(ax)
    axs[0].set_ylabel("executor prompt tokens (median)", fontsize=9)
    axs[0].legend(fontsize=8, frameon=False)
    fig.tight_layout()
    fig.savefig(FIG / "fig1_context_growth.png", dpi=150)
    plt.close(fig)
    _csv("fig1_context_growth", data)

    # 2 cache reuse vs compression frequency (natural + controlled hi n8)
    fig, ax = plt.subplots(figsize=(6.5, 3.6))
    data = []
    for mk, (lab, rows) in zip(("o", "s"), [("controlled hi n8", [r for r in crow if r["cell"] == "loop_hi_n8"]),
                                            ("natural n8", nrow)], strict=True):
        for s in ORDER:
            x = [r for r in rows if r["strategy"] == s]
            if not x:
                continue
            fx, fy = st.mean(r["n_compressions"] for r in x), med([r["cached_frac"] for r in x])
            ax.scatter(fx, fy, marker=mk, s=40, color=COL[s], edgecolor="white", linewidth=0.8)
            ax.annotate(s, (fx, fy), fontsize=7, xytext=(4, 2), textcoords="offset points")
            data.append({"set": lab, "strategy": s, "compressions_per_wf": fx, "cached_frac_median": fy})
    ax.set_xlabel("compressions per workflow (mean)  [B1: window, 0]", fontsize=9)
    ax.set_ylabel("cached fraction of input (median)", fontsize=9)
    ax.set_title("circles: controlled hi n8 · squares: natural n8", fontsize=8)
    style(ax)
    fig.tight_layout()
    fig.savefig(FIG / "fig2_cache_vs_compression.png", dpi=150)
    plt.close(fig)
    _csv("fig2_cache_vs_compression", data)

    # 3 e2e vs context length (per workflow: peak prompt vs e2e per round)
    fig, ax = plt.subplots(figsize=(6.5, 3.6))
    data = []
    for s in ORDER:
        x = [r for r in crow if r["strategy"] == s and r["cell"].startswith("loop_hi")]
        if x:
            ax.scatter([r["peak_prompt"] for r in x], [r["e2e_per_round"] for r in x], s=22, color=COL[s], label=s,
                       edgecolor="white", linewidth=0.6)
            data += [{"strategy": s, "cell": r["cell"], "peak_prompt": r["peak_prompt"],
                      "e2e_per_round": r["e2e_per_round"]} for r in x]
    ax.set_xlabel("peak prompt tokens in workflow", fontsize=9)
    ax.set_ylabel("e2e seconds per completed round", fontsize=9)
    ax.set_title("controlled, high growth (n = 2, 4, 8)", fontsize=9)
    ax.legend(fontsize=8, frameon=False, ncol=3)
    style(ax)
    fig.tight_layout()
    fig.savefig(FIG / "fig3_e2e_vs_context.png", dpi=150)
    plt.close(fig)
    _csv("fig3_e2e_vs_context", data)

    # 4 compression overhead vs computation saved (vs A2, same seed/task)
    fig, ax = plt.subplots(figsize=(6.5, 3.6))
    data = []
    for lab, rows, key in [("controlled", crow, "seed"), ("natural", nrow, "task_id")]:
        ref = {(r["cell"], r[key]): r for r in rows if r["strategy"] == "A2"}
        for r in rows:
            a = ref.get((r["cell"], r[key]))
            if r["n_compressions"] and a and r["computed_tokens"] is not None and a["computed_tokens"] is not None:
                saved = a["computed_tokens"] - r["computed_tokens"]
                ax.scatter(saved, r["compress_s"], s=22, color=COL[r["strategy"]], marker="o" if lab == "controlled" else "s",
                           edgecolor="white", linewidth=0.6)
                data.append({"set": lab, "strategy": r["strategy"], "computed_tokens_saved_vs_A2": saved,
                             "compress_s": r["compress_s"], "e2e_diff_vs_A2_s": r["e2e_s"] - a["e2e_s"]})
    ax.axvline(0, color="#999", lw=0.8)
    ax.set_xlabel("prompt tokens computed: A2 minus strategy (same input)", fontsize=9)
    ax.set_ylabel("time spent in summarizer calls, s", fontsize=9)
    ax.set_title("circles controlled · squares natural (C2 orange, D80 green, D60 purple)", fontsize=8)
    style(ax)
    fig.tight_layout()
    fig.savefig(FIG / "fig4_overhead_vs_savings.png", dpi=150)
    plt.close(fig)
    _csv("fig4_overhead_vs_savings", data)

    # 5 quality vs compression ratio (natural)
    fig, ax = plt.subplots(figsize=(6.5, 3.6))
    data = []
    a2 = N["summary"].get("A2", {}).get("peak_prompt_median")
    for s in ORDER:
        v = N["summary"].get(s)
        if not v or not a2:
            continue
        ratio = v["peak_prompt_median"] / a2
        ax.scatter(ratio, 100 * v["acc_strict"], s=45, color=COL[s], marker="o", edgecolor="white")
        ax.scatter(ratio, 100 * v["retained"], s=45, color=COL[s], marker="^", edgecolor="white")
        ax.annotate(s, (ratio, 100 * v["acc_strict"]), fontsize=7, xytext=(4, 2), textcoords="offset points")
        data.append({"strategy": s, "peak_prompt_ratio_vs_A2": ratio, "acc_strict_pct": 100 * v["acc_strict"],
                     "retained_pct": 100 * v["retained"], "completed_pct": 100 * v["completed"]})
    ax.set_xlabel("median peak prompt relative to A2", fontsize=9)
    ax.set_ylabel("%  (● accuracy, overflow = wrong;  ▲ code retained)", fontsize=9)
    ax.set_title("natural regime, n = 8", fontsize=9)
    style(ax)
    fig.tight_layout()
    fig.savefig(FIG / "fig5_quality_vs_compression.png", dpi=150)
    plt.close(fig)
    _csv("fig5_quality_vs_compression", data)

    # 6 break-even view: e2e relative to A2 by n (controlled hi)
    fig, ax = plt.subplots(figsize=(6.5, 3.6))
    data = []
    for s in ("A", "B1", "C2", "D80"):
        xs, ys = [], []
        for n in (2, 4, 8):
            p = C.get(f"loop_hi_n{n}", {}).get("paired", {}).get(f"{s}_vs_A2")
            if p and p["median"] is not None:
                xs.append(n)
                ys.append(100 * p["median"])
                data.append({"strategy": s, "n": n, "rel_e2e_vs_A2_pct": 100 * p["median"], "n_pairs": p["n"]})
        if xs:
            ax.plot(xs, ys, marker="o", lw=2, color=COL[s], label=s)
    ax.axhline(0, color="#444", lw=0.8)
    ax.axhline(-5, color="#999", lw=0.8, ls="--")
    ax.set_xticks([2, 4, 8])
    ax.set_xlabel("loop rounds n (controlled, high growth)", fontsize=9)
    ax.set_ylabel("e2e vs A2, % (median; both completed)", fontsize=9)
    ax.legend(fontsize=8, frameon=False)
    style(ax)
    fig.tight_layout()
    fig.savefig(FIG / "fig6_break_even.png", dpi=150)
    plt.close(fig)
    _csv("fig6_break_even", data)


def _csv(name, rows):
    if rows:
        with (FIG / f"{name}.csv").open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)


def main() -> None:
    crow = load(CR)
    nrow = load(NR, load_references(ROOT / "data/e1/references.jsonl")) if (NR / "workflows.jsonl").exists() else []
    C = controlled(crow)
    N = natural(nrow) if nrow else {}
    V = verdict(C, N)
    integ = {"controlled_workflows": len(crow), "natural_workflows": len(nrow),
             "errors": sum(r["status"] != "ok" for r in crow + nrow)}
    out = {"integrity": integ, "controlled": C, "natural": N, "verdict": V}
    TAB.mkdir(parents=True, exist_ok=True)
    (TAB / "pilot.json").write_text(json.dumps(out, indent=1, default=str) + "\n")
    flat = [{k: v for k, v in r.items() if k not in ("exec_prompts", "after_change_uncached")} for r in crow + nrow]
    with (TAB / "pilot_workflows.csv").open("w", newline="") as f:
        keys = sorted({k for r in flat for k in r})
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(flat)
    if nrow:
        figures(crow, nrow, C, N)
    print(json.dumps({"integrity": integ, "verdict": V}, indent=1))


if __name__ == "__main__":
    main()
