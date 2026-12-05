"""E1.5 figures (PNG + CSV table each) from frozen confirmatory summaries. Pure post-processing.

  uv run python scripts/e15_figures.py

fig01_cliff_vs_pool    steady-state throughput vs concurrency, WL-A, per KV pool size (B01_confirm + B02 cap arms)
fig02_onset_pred_meas  predicted vs measured cliff onset (B02, both onset rules), y = x reference
fig03_b03_delay        steady-state throughput and parent-prefix survival vs dependency delay (B03)
fig04_b05_goodput      open-loop goodput per policy, per-seed points + mean (B05_confirm [+ B06 variants])
Palette: validated categorical slots 1-4 (light); identity is never color-alone (direct labels, markers, CSV).
"""
import csv
import json
import statistics as st
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
TAB = ROOT / "results/e1_5/tables"
OUT = ROOT / "results/e1_5/figures"
S = ["#257de0", "#f47230", "#00b894", "#f2a600"]  # validated (scripts/validate_palette.js, light): PASS, contrast WARN
TXT, TXT2, GRID, MUTED = "#191919", "#666666", "#e6e6e6", "#9c9c9c"
MARK = ["o", "s", "^", "D"]

plt.rcParams.update({"font.size": 10, "axes.edgecolor": GRID, "axes.labelcolor": TXT2, "xtick.color": TXT2,
                     "ytick.color": TXT2, "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
                     "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True, "text.color": TXT,
                     "legend.frameon": False, "figure.dpi": 150})


def jl(p):
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()]


def table(name, header, rows):
    with (OUT / f"{name}.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def fig01(rows):
    arms = {"0.5× pool (2,331 blocks)": "B02_cap050", "0.75× pool (3,496)": "B02_cap075",
            "1.0× pool (4,662)": "B01c_WLA", "≈1.6× pool (7,420)": "B02_caphi"}
    fig, ax = plt.subplots(figsize=(7.2, 4.2))
    out = []
    for i, (label, key) in enumerate(arms.items()):
        pts = defaultdict(list)
        for r in rows:
            n = r["run"]
            if "_".join(n.split("_")[:2]) == key and "wave" not in n:
                pts[r["concurrency"]].append(r["ss_wf_per_s"])
        cs = sorted(pts)
        ys = [st.mean(pts[c]) for c in cs]
        for c in cs:
            ax.scatter([c] * len(pts[c]), pts[c], s=10, color=S[i], alpha=0.35, linewidths=0, zorder=2)
            out.append([label, c, len(pts[c]), round(st.mean(pts[c]), 4), round(min(pts[c]), 4), round(max(pts[c]), 4)])
        ax.plot(cs, ys, color=S[i], lw=2, marker=MARK[i], ms=8, mec="white", mew=1.5, zorder=3, label=label)
        top = max(range(len(cs)), key=lambda j: ys[j])  # label the first post-cliff point, below it (x differ by >= 6)
        j = min(top + 1, len(cs) - 1)
        ax.annotate(label.split(" (")[0], (cs[j], ys[j]), xytext=(0, -16), textcoords="offset points",
                    ha="center", fontsize=9, color=TXT)
    ax.set_xlabel("concurrent workflows (closed loop, c)")
    ax.set_ylabel("steady-state throughput (workflows/s)")
    ax.set_ylim(0, 1.0)
    ax.set_xlim(0, 44)
    ax.legend(loc="lower left", fontsize=8.5)
    ax.set_title("WL-A throughput cliff moves with KV pool size (mean of 3 seeds; dots = runs)", fontsize=10,
                 loc="left", color=TXT)
    fig.tight_layout()
    fig.savefig(OUT / "fig01_cliff_vs_pool.png")
    plt.close(fig)
    table("fig01_cliff_vs_pool", ["arm", "c", "n", "ss_mean", "ss_min", "ss_max"], out)


def fig02():
    d = json.loads((TAB / "b02_onsets.json").read_text())
    names = {"B02_cap050": "0.5× pool", "B02_cap075": "0.75× pool", "B01c_WLA": "1.0× pool",
             "B02_caphi": "≈1.6× pool", "B02_len600": "600-word docs"}
    fig, ax = plt.subplots(figsize=(5.2, 4.6))
    ax.plot([0, 70], [0, 70], color=MUTED, lw=1, ls="--", zorder=1)
    ax.fill_between([0, 70], [0, 70 * 0.75], [0, 70 * 1.25], color=GRID, alpha=0.6, lw=0, zorder=0)
    ax.text(69, 47, "±25% band", fontsize=8, color=TXT2, ha="right")
    out = []
    for k, lab in names.items():
        v = d[k]
        lo, hi = sorted([v["thr"]["onset"], v["evc"]["onset"]])
        ax.plot([v["pred"], v["pred"]], [lo, hi], color=S[0], lw=2, zorder=2)
        ax.scatter([v["pred"]], [(lo + hi) / 2], color=S[0], s=64, edgecolors="white", linewidths=1.5, zorder=3)
        ax.annotate(lab, (v["pred"], (lo + hi) / 2), xytext=(7, -3), textcoords="offset points", fontsize=8.5)
        out.append([lab, v["pool_blocks"], v["pred"], v["thr"]["onset"], v["evc"]["onset"],
                    v["thr"]["bracket"], v["evc"]["bracket"]])
    ax.set_xlim(0, 72)
    ax.set_ylim(0, 72)
    ax.set_xlabel("predicted onset c* = pool / footprint (pre-registered)")
    ax.set_ylabel("measured onset (bar = range of two rules)")
    ax.set_title("H1: predicted vs measured cliff onset", fontsize=10, loc="left")
    fig.tight_layout()
    fig.savefig(OUT / "fig02_onset_pred_meas.png")
    plt.close(fig)
    table("fig02_onset_pred_meas", ["arm", "pool_blocks", "predicted", "onset_thr", "onset_evc", "bracket_thr",
                                    "bracket_evc"], out)


def fig03(rows):
    g = defaultdict(list)
    for r in rows:
        if r["run"].startswith("B03_WLA"):
            g[(r["run"].split("_")[2], r["gap_s"])].append(r)
    fig, ax = plt.subplots(figsize=(6.4, 4.0))
    out = []
    for i, (p, c) in enumerate((("low", 8), ("med", 16), ("high", 20))):
        gaps = sorted(gg for pp, gg in g if pp == p)
        ys = [st.mean(x["ss_wf_per_s"] for x in g[(p, gg)]) for gg in gaps]
        for gg in gaps:
            rs = g[(p, gg)]
            ev = sum(x["dep_evicted_before_submit"] + x["dep_evicted_while_queued"] for x in rs)
            jn = sum(x["dep_joined"] for x in rs)
            out.append([p, c, gg, len(rs), round(st.mean(x["ss_wf_per_s"] for x in rs), 4), jn, ev,
                        round(1 - ev / jn, 4) if jn else None])
        ax.plot(gaps, ys, color=S[i], lw=2, marker=MARK[i], ms=8, mec="white", mew=1.5, label=f"{p} pressure (c = {c})")
        ax.annotate(f"c = {c}", (gaps[-1], ys[-1]), xytext=(6, 0), textcoords="offset points", va="center", fontsize=9)
    ax.set_xlabel("dependency delay between parent end and child submit (s)")
    ax.set_ylabel("steady-state throughput (workflows/s)")
    ax.set_ylim(0, None)
    ax.set_xlim(-0.3, 11.5)
    ax.legend(fontsize=8.5, loc="upper right")
    ax.set_title("H2: delay lowers throughput, but parent-prefix survival is 1.000 everywhere", fontsize=10, loc="left")
    fig.tight_layout()
    fig.savefig(OUT / "fig03_b03_delay.png")
    plt.close(fig)
    table("fig03_b03_delay", ["pressure", "c", "gap_s", "n", "ss_mean", "dep_joined", "dep_evicted", "survival"], out)


def fig04():
    d = json.loads((TAB / "b05.json").read_text())
    extra = json.loads((TAB / "b06.json").read_text()) if (TAB / "b06.json").exists() else {"rows": []}
    rows = d["rows"] + extra["rows"]
    fig, axes = plt.subplots(1, 2, figsize=(9.6, 4.4), sharey=False)
    out = []
    for ax, wl in zip(axes, ("WL-A", "WL-M")):
        g = defaultdict(list)
        for r in rows:
            if r["workload"] == wl:
                g[r["run"].split("_", 2)[2].rsplit("_s", 1)[0]].append(r["goodput"])
        labels = sorted(g, key=lambda k: st.mean(g[k]))
        for y, lb in enumerate(labels):
            is_wa = lb.startswith("workflow_aware")
            col = S[0] if is_wa else MUTED
            m = st.mean(g[lb])
            ax.barh(y, m, height=0.55, color=col, alpha=0.9 if is_wa else 0.55, zorder=2)
            ax.scatter(g[lb], [y] * len(g[lb]), s=22, color=TXT, zorder=3, linewidths=0)
            ax.text(1.0, y, f"{m:.3f}", va="center", ha="right", fontsize=8.5, color=TXT,
                    transform=ax.get_yaxis_transform())  # mean in a fixed right-hand column (clear of the seed dots)
            out.append([wl, lb, len(g[lb]), round(m, 4)] + [round(x, 4) for x in g[lb]])
        ax.set_yticks(range(len(labels)), labels, fontsize=8.5)
        ax.set_xlabel("goodput (workflows within SLO per s)")
        ax.set_title(f"{wl} (λ = {'0.8' if wl == 'WL-A' else '1.4'} wf/s)", fontsize=10, loc="left")
        ax.grid(axis="y", visible=False)
        ax.set_xlim(0, max(max(v) for v in g.values()) * 1.3)
    fig.suptitle("Admission policies, open loop: bar = mean of 3 paired seeds, dots = seeds; blue = workflow-aware",
                 fontsize=10, x=0.01, ha="left")
    fig.tight_layout()
    fig.savefig(OUT / "fig04_policy_goodput.png")
    plt.close(fig)
    table("fig04_policy_goodput", ["workload", "policy", "n", "goodput_mean", "seed_1", "seed_2", "seed_3"], out)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rows = jl(TAB / "run_summary_confirm.jsonl")
    fig01(rows)
    fig02()
    fig03(rows)
    fig04()
    print(sorted(p.name for p in OUT.iterdir()))


if __name__ == "__main__":
    main()
