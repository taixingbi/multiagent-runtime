"""E1 figures generated directly from result tables (authorization section 15, required figures).

  uv run python scripts/figures.py [--mock]

Reads results/e1/tables/run_summary.jsonl (scripts/aggregate.py) and B02 micro.jsonl. Writes, per figure,
results/e1/figures/figNN_<name>.png plus figNN_<name>.csv holding exactly the plotted values (the table view
required because three palette colors sit below 3:1 contrast on white). Performance points are means over
independent runs; error bars are min-max across runs (n is in the CSV), never request-level spread.
Figures whose input runs do not exist yet are skipped and listed.

Fig 1 (architecture) is a diagram in the final report; Fig 2 (memory) is drawn here from the B02 table.
Fig 14 (retention-policy comparison) is produced by B08 only if the simulator qualifies.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
# dataviz reference palette, light mode, fixed order (validated: CVD/normal-vision PASS, contrast WARN)
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600"]
MARKERS = ["o", "s", "^", "D"]
TEXT, TEXT2, GRID = "#1f1f1f", "#6b6b6b", "#e6e6e6"


def style(ax, title: str, xlabel: str, ylabel: str) -> None:
    ax.set_title(title, loc="left", fontsize=11, color=TEXT)
    ax.set_xlabel(xlabel, color=TEXT2)
    ax.set_ylabel(ylabel, color=TEXT2)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(GRID)
    ax.tick_params(colors=TEXT2)


def agg(rows: list[dict], key, metric: str) -> dict:
    """{x: (mean, min, max, n)} over runs, grouping by key(row)."""
    g = defaultdict(list)
    for r in rows:
        if r.get(metric) is not None:
            g[key(r)].append(r[metric])
    return {k: (sum(v) / len(v), min(v), max(v), len(v)) for k, v in sorted(g.items())}


def save(fig, out: Path, name: str, table: list[dict]) -> str:
    fig.tight_layout()
    fig.savefig(out / f"{name}.png", dpi=160)
    plt.close(fig)
    if table:
        with (out / f"{name}.csv").open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(table[0]))
            w.writeheader()
            w.writerows(table)
    return name


def lines(out: Path, name: str, title: str, xlabel: str, ylabel: str, series: dict[str, dict], log_x=False):
    """series: label -> {x: (mean, lo, hi, n)}; one line per label, fixed color order, legend + markers."""
    series = {k: v for k, v in series.items() if v}
    if not series:
        return None
    fig, ax = plt.subplots(figsize=(6, 3.6))
    table = []
    for i, (lab, pts) in enumerate(series.items()):
        xs = list(pts)
        m = [pts[x][0] for x in xs]
        err = [[pts[x][0] - pts[x][1] for x in xs], [pts[x][2] - pts[x][0] for x in xs]]
        ax.errorbar(xs, m, yerr=err, color=SERIES[i % 4], marker=MARKERS[i % 4], markersize=6, linewidth=2,
                    capsize=3, label=lab)
        table += [{"series": lab, "x": x, "mean": pts[x][0], "min": pts[x][1], "max": pts[x][2], "n_runs": pts[x][3]}
                  for x in xs]
    if log_x:
        ax.set_xscale("log", base=2)
        ax.set_xticks(sorted({x for p in series.values() for x in p}))
        ax.get_xaxis().set_major_formatter(matplotlib.ticker.ScalarFormatter())
    style(ax, title, xlabel, ylabel)
    if len(series) > 1:
        ax.legend(frameon=False, fontsize=9, labelcolor=TEXT, loc="upper left", bbox_to_anchor=(1.01, 1))
    return save(fig, out, name, table)


def bars(out: Path, name: str, title: str, ylabel: str, groups: dict[str, dict[str, tuple]], ylim=None):
    """groups: category -> {series label: (mean, lo, hi, n)}; grouped bars with 2px gaps and min-max whiskers."""
    groups = {k: v for k, v in groups.items() if v}
    if not groups:
        return None
    labels = sorted({s for g in groups.values() for s in g})
    fig, ax = plt.subplots(figsize=(6, 3.6))
    w = 0.8 / len(labels)
    table = []
    for i, lab in enumerate(labels):
        xs, m, lo, hi = [], [], [], []
        for j, (cat, g) in enumerate(groups.items()):
            if lab in g:
                xs.append(j + (i - (len(labels) - 1) / 2) * w)
                m.append(g[lab][0])
                lo.append(g[lab][0] - g[lab][1])
                hi.append(g[lab][2] - g[lab][0])
                table.append({"group": cat, "series": lab, "mean": g[lab][0], "min": g[lab][1], "max": g[lab][2],
                              "n": g[lab][3]})
        ax.bar(xs, m, width=w, color=SERIES[i % 4], edgecolor="white", linewidth=2, label=lab,
               yerr=[lo, hi], error_kw={"ecolor": TEXT2, "capsize": 3, "linewidth": 1})
    ax.set_xticks(range(len(groups)), list(groups))
    if ylim:
        ax.set_ylim(*ylim)
    style(ax, title, "", ylabel)
    if len(labels) > 1:
        ax.legend(frameon=False, fontsize=9, labelcolor=TEXT, loc="upper left", bbox_to_anchor=(1.01, 1))
    return save(fig, out, name, table)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mock", action="store_true")
    a = ap.parse_args()
    base = ROOT / "results/e1" / ("_mock" if a.mock else "")
    raw = ROOT / "results/e1/raw" / ("_mock" if a.mock else "")
    out = base / "figures"
    out.mkdir(parents=True, exist_ok=True)
    rows = [json.loads(x) for x in (base / "tables/run_summary.jsonl").read_text().splitlines()]
    syn = [r for r in rows if r["tasks"] == "synthetic"]
    made, skipped = [], []

    def note(n, label):
        (made if n else skipped).append(label)

    # Fig 3: cache reuse vs shared-context length (B05 cold sweep, W2 P0)
    b05 = [r for r in syn if r["run"].startswith("B05_apc_cold") and r["workload"] == "W2"]
    note(lines(out, "fig03_reuse_vs_shared_length", "Cached-token fraction vs shared-context length (W2, P0, cold)",
               "document words", "cached-token fraction", {"APC on": agg(b05, lambda r: r["doc_words"],
                                                                         "token_cached_frac")}), "fig03")
    # Fig 4: TTFT vs input length (B02 microbenchmark)
    micro = []
    for ph in ("apc", "noapc"):
        p = raw / f"B02_micro_{ph}" / "micro.jsonl"
        if p.exists():
            micro += [json.loads(x) for x in p.read_text().splitlines()]
    ser = {}
    for cond in ("noapc", "cold", "warm", "nonmatch"):
        g = defaultdict(list)
        for r in micro:
            if r["cond"] == cond and r["ttft_ms"] is not None:
                g[r["target_len"]].append(r["ttft_ms"])
        ser[cond] = {k: (sum(v) / len(v), min(v), max(v), len(v)) for k, v in sorted(g.items())}
    note(lines(out, "fig04_ttft_vs_input_length", "TTFT vs input length (B02; whiskers = min-max over reps)",
               "input tokens", "TTFT (ms)", ser, log_x=True), "fig04")
    # Fig 5: cold vs warm (B05 W2 P0, doc_words 1200)
    cw = [r for r in syn if r["run"].startswith(("B05_apc_cold_W2_P0", "B05_apc_warm_W2_P0"))]
    note(bars(out, "fig05_cold_vs_warm", "Cold vs warm cache (W2, P0, synthetic)", "TTFT p50 (ms)",
              {"TTFT p50": agg(cw, lambda r: "warm" if r["warm"] else "cold", "ttft_p50")}), "fig05")
    # Fig 6-11: B07 main matrix only (frozen, 3 runs per configuration; pilot runs are excluded), one part each.
    part = lambda p: [r for r in syn if r["run"].startswith(f"B07m_{p}_")]
    by_c = lambda r: r["concurrency"]
    a_, b_ = part("A"), part("B")
    note(lines(out, "fig06_ttft_vs_concurrency", "TTFT p95 vs concurrent workflows (B07 A/B, W4, P2)",
               "concurrent workflows", "TTFT p95 (ms)",
               {"1,200-word docs": agg(a_, by_c, "ttft_p95"), "2,400-word docs": agg(b_, by_c, "ttft_p95")},
               log_x=True), "fig06")
    note(lines(out, "fig07_wf_latency_vs_concurrency", "Workflow latency p50 vs concurrent workflows (B07 A/B)",
               "concurrent workflows", "workflow latency p50 (ms)",
               {"1,200-word docs": agg(a_, by_c, "wf_lat_p50"), "2,400-word docs": agg(b_, by_c, "wf_lat_p50")},
               log_x=True), "fig07")
    note(lines(out, "fig08_kv_usage_vs_concurrency", "Peak KV cache usage vs concurrent workflows (B07 A/B)",
               "concurrent workflows", "peak KV usage (fraction of pool)",
               {"1,200-word docs": agg(a_, by_c, "kv_usage_max"), "2,400-word docs": agg(b_, by_c, "kv_usage_max")},
               log_x=True), "fig08")
    note(lines(out, "fig08b_reuse_vs_concurrency", "Cached-token fraction vs concurrent workflows (B07 A/B)",
               "concurrent workflows", "cached-token fraction",
               {"1,200-word docs": agg(a_, by_c, "token_cached_frac"),
                "2,400-word docs": agg(b_, by_c, "token_cached_frac")}, log_x=True), "fig08b")
    note(lines(out, "fig09_throughput_vs_shared_fraction", "Workflow throughput vs shared-document fraction (B07 C)",
               "fraction of workflows sharing one document set", "workflows / s",
               {"P2, c=8": agg(part("C"), lambda r: r["shared_fraction"], "wf_per_s")}), "fig09")
    d_ = part("D")
    note(lines(out, "fig10_reuse_vs_dependency_delay", "Throughput vs dependency delay (B07 D, c=24, 2,400 words)",
               "delay between dependent agents (s)", "workflows / s",
               {"P3": agg(d_, lambda r: r["gap_s"], "wf_per_s")}), "fig10")
    note(lines(out, "fig10b_gpu_util_vs_dependency_delay", "GPU utilisation vs dependency delay (B07 D)",
               "delay between dependent agents (s)", "GPU utilisation (%)",
               {"P3": agg(d_, lambda r: r["gap_s"], "gpu_util_mean")}), "fig10b")
    # Fig 11: mixed short/long workload, per-class tail latency (from scripts/b09_stats.py)
    mx = base / "tables/b09_b07_mixed.json"
    if mx.exists():
        m = json.loads(mx.read_text())["mean_over_runs"]
        t = lambda c, k: (m[c][k]["mean"], m[c][k]["min"], m[c][k]["max"], m[c][k]["n"])
        note(bars(out, "fig11_mixed_tail_latency", "TTFT by document class, mixed workload (B07 E, c=16)",
                  "TTFT (ms)", {q: {"300-word docs": t("short", f"ttft_{q}"), "2,400-word docs": t("long", f"ttft_{q}")}
                                for q in ("p50", "p95", "p99")}), "fig11")
    else:
        skipped.append("fig11 (run scripts/b09_stats.py first)")
    # Fig 2: GPU memory allocation (B02 table; vLLM log + nvidia-smi)
    mem = {"model weights": 14.25, "KV cache pool": 3.98, "activations, graphs, context": 1.48,
           "not allocated": 24.0 - 19.71}
    fig, ax = plt.subplots(figsize=(6, 2.2))
    left, tbl = 0.0, []
    for i, (k, v) in enumerate(mem.items()):
        col = SERIES[i] if i < 3 else "#d9d9d9"
        ax.barh([0], [v], left=left, color=col, edgecolor="white", linewidth=2, height=0.5, label=f"{k} ({v:.2f} GiB)")
        left += v
        tbl.append({"component": k, "gib": v})
    ax.set_yticks([])
    style(ax, "GPU memory (GiB), RTX 3090 24 GiB, Qwen2.5-7B fp16, util 0.80", "", "")
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.legend(frameon=False, fontsize=8, labelcolor=TEXT, loc="upper center", bbox_to_anchor=(0.5, -0.25), ncol=2)
    made.append(save(fig, out, "fig02_gpu_memory", tbl) and "fig02")
    # Fig 12: reuse vs prompt organization, APC on/off factorial (W2 synthetic)
    w2 = [r for r in syn if r["workload"] == "W2" and r["block"] in ("B04", "B05", "B06") and r["doc_words"] == 1200
          and not r["warm"]]
    lays = ("P0", "P1", "P2", "P3")
    reuse = {lay: agg([r for r in w2 if r["layout"] == lay], lambda r: r["server_apc"], "token_cached_frac")
             for lay in lays}
    note(bars(out, "fig12_reuse_vs_layout", "Cached-token fraction by prompt layout (W2, synthetic, APC on)",
              "cached-token fraction", {lay: ({"APC on": reuse[lay]["True"]} if "True" in reuse[lay] else {})
                                        for lay in lays}, ylim=(0, 1)), "fig12")
    note(bars(out, "fig12b_ttft_vs_layout", "TTFT p50 by prompt layout and caching (W2, synthetic)", "TTFT p50 (ms)",
              {lay: {("APC on" if k == "True" else "APC off"): v for k, v in agg(
                  [r for r in w2 if r["layout"] == lay], lambda r: r["server_apc"], "ttft_p50").items()}
               for lay in ("P0", "P1", "P2", "P3")}), "fig12b")
    # Fig 13: correctness vs prompt organization (real tasks)
    real = [r for r in rows if r["tasks"] == "real" and r.get("accuracy") is not None and r["server_apc"] == "True"]
    acc = {lay: agg([r for r in real if r["layout"] == lay], lambda r: "all", "accuracy") for lay in lays}
    note(bars(out, "fig13_accuracy_vs_layout", "Final-answer accuracy by prompt layout (real tasks, APC on)",
              "accuracy", {lay: ({"accuracy": acc[lay]["all"]} if acc[lay] else {}) for lay in lays},
              ylim=(0, 1)), "fig13")
    print(json.dumps({"made": made, "skipped": skipped, "out": str(out.relative_to(ROOT))}))


if __name__ == "__main__":
    main()
