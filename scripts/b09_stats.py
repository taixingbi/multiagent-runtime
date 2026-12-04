"""B09: statistics over all valid E1 runs (run = replication unit; task-paired tests for correctness).

  uv run python scripts/b09_stats.py

Reads results/e1/tables/run_summary.jsonl and results/e1/raw/<run>/ (request_ledger, scores, micro);
writes results/e1/tables/b09_*.json. Deterministic (fixed bootstrap seed).
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from e1.stats import bootstrap_ci, diff_ci, mcnemar_exact, paired_acc_diff_ci, pct

RES = ROOT / "results/e1"
RAW = RES / "raw"
TAB = RES / "tables"


def jl(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []


RUNS = {r["run"]: r for r in jl(TAB / "run_summary.jsonl")}


def vals(prefix: str, key: str) -> list[float]:
    return [RUNS[n][key] for n in sorted(RUNS) if n.startswith(prefix) and RUNS[n].get(key) is not None]


def ci(xs: list[float]) -> dict:
    p, lo, hi = bootstrap_ci(xs)
    return {"mean": p, "lo": lo, "hi": hi, "min": min(xs) if xs else None, "max": max(xs) if xs else None,
            "n": len(xs)}


def correct_map(run: str) -> dict[str, bool]:
    return {s["task_id"]: bool(s["correct"]) for s in jl(RAW / run / "scores.jsonl")}


def answers(run: str) -> dict[str, str]:
    return {s["task_id"]: s.get("final_answer") for s in jl(RAW / run / "scores.jsonl")}


def b02() -> dict:
    out = {}
    for ph in ("apc", "noapc"):
        rows = jl(RAW / f"B02_micro_{ph}" / "micro.jsonl")
        by = defaultdict(list)
        for r in rows:
            by[(r["cond"], r["target_len"])].append(r)
        out[ph] = {f"{c}|{n}": {"ttft_p50": pct([r["ttft_ms"] for r in v], 50),
                                "ttft_min": min(r["ttft_ms"] for r in v), "ttft_max": max(r["ttft_ms"] for r in v),
                                "cached": sorted({r["cached_tokens"] for r in v}),
                                "decode_tok_s_p50": pct([r["decode_tok_s"] for r in v], 50), "n": len(v)}
                   for (c, n), v in sorted(by.items(), key=lambda kv: (kv[0][1], kv[0][0]))}
        out[ph + "_cached_total"] = sum(r["cached_tokens"] for r in rows)
    return out


PERF_KEYS = ("token_cached_frac", "ttft_p50", "ttft_p95", "wf_lat_p50", "srv_prefill_ms", "srv_decode_ms",
             "wf_per_s")


def b04_vs_b05() -> dict:
    pairs = {"W2_P0": ("B04_noapc_W2_P0_syn_r", "B05_apc_cold_W2_P0_syn_r"),
             "W1_P0": ("B04_noapc_W1_P0_syn_r", "B05_apc_cold_W1_P0_syn_r")}
    out = {}
    for k, (off, on) in pairs.items():
        out[k] = {m: {"apc_off": ci(vals(off, m)), "apc_on": ci(vals(on, m)), "on_minus_off": diff_ci(
            vals(off, m), vals(on, m))} for m in PERF_KEYS}
    a, b = correct_map("B04_noapc_W2_P0_real"), correct_map("B05_apc_W2_P0_real")
    p, lo, hi = paired_acc_diff_ci(a, b)
    aa, ab = answers("B04_noapc_W2_P0_real"), answers("B05_apc_W2_P0_real")
    common = sorted(set(aa) & set(ab))
    out["real_W2_P0"] = {"mcnemar": mcnemar_exact(a, b), "diff_on_minus_off": {"diff": p, "lo": lo, "hi": hi},
                         "identical_final_answers": sum(aa[t] == ab[t] for t in common), "n": len(common)}
    return out


def factorial() -> dict:
    """Layout x APC, W2 synthetic 1,200-word documents (cold runs, cache reset per run)."""
    pre = {("P0", "on"): "B05_apc_cold_W2_P0_syn_r", ("P0", "off"): "B04_noapc_W2_P0_syn_r"}
    for lay in ("P1", "P2", "P3"):
        pre[(lay, "on")] = f"B06_apc_W2_{lay}_syn_r"
        pre[(lay, "off")] = f"B06_noapc_W2_{lay}_syn_r"
    out = {}
    for lay in ("P0", "P1", "P2", "P3"):
        on, off = pre[(lay, "on")], pre[(lay, "off")]
        out[lay] = {m: {"on": ci(vals(on, m)), "off": ci(vals(off, m)),
                        "on_minus_off": diff_ci(vals(off, m), vals(on, m))} for m in PERF_KEYS}
        out[lay]["input_tokens_per_req"] = (sum(vals(on, "input_tokens")) / sum(vals(on, "requests")))
    # layout effect with APC off isolates prompt-length/ordering cost from caching
    out["layout_vs_P0_apc_off_wf_lat_p50"] = {lay: diff_ci(vals(pre[("P0", "off")], "wf_lat_p50"),
                                                           vals(pre[(lay, "off")], "wf_lat_p50"))
                                              for lay in ("P1", "P2", "P3")}
    out["layout_vs_P0_apc_on_wf_lat_p50"] = {lay: diff_ci(vals(pre[("P0", "on")], "wf_lat_p50"),
                                                          vals(pre[(lay, "on")], "wf_lat_p50"))
                                             for lay in ("P1", "P2", "P3")}
    return out


def real_layouts() -> dict:
    base = correct_map("B05_apc_W2_P0_real")
    out = {"P0": {"acc": sum(base.values()) / len(base), "n": len(base)}}
    for lay in ("P1", "P2", "P3"):
        c = correct_map(f"B06_apc_W2_{lay}_real")
        p, lo, hi = paired_acc_diff_ci(base, c)
        out[lay] = {"acc": sum(c.values()) / len(c), "n": len(c), "mcnemar_vs_P0": mcnemar_exact(base, c),
                    "diff_vs_P0": {"diff": p, "lo": lo, "hi": hi}}
    # verifier effects by layout
    for lay, run in (("P0", "B05_apc_W2_P0_real"), ("P1", "B06_apc_W2_P1_real"), ("P2", "B06_apc_W2_P2_real"),
                     ("P3", "B06_apc_W2_P3_real")):
        eff = defaultdict(int)
        for s in jl(RAW / run / "scores.jsonl"):
            eff[s.get("verifier_effect") or "none"] += 1
        out[lay]["verifier_effect"] = dict(eff)
        dom = defaultdict(list)
        for s in jl(RAW / run / "scores.jsonl"):
            dom[s["domain"]].append(bool(s["correct"]))
        out[lay]["by_domain"] = {d: sum(v) / len(v) for d, v in dom.items()}
    return out


def b07_parts() -> dict:
    groups = defaultdict(list)
    for n in RUNS:
        if n.startswith("B07m_"):
            groups[n.rsplit("_r", 1)[0]].append(n)
    keys = ("token_cached_frac", "wf_per_s", "wf_lat_p50", "wf_lat_p95", "ttft_p50", "ttft_p95", "kv_usage_max",
            "kv_usage_mean", "preemptions", "gpu_util_mean", "srv_queue_ms", "waiting_mean")
    return {g: {k: ci([RUNS[n][k] for n in sorted(ns) if RUNS[n].get(k) is not None]) for k in keys}
            for g, ns in sorted(groups.items())}


def b07_mixed_classes() -> dict:
    """B07 E: per-class (300-word vs 2,400-word documents) tail latency; class from the planner's input length."""
    per_run = {}
    for n in sorted(RUNS):
        if not n.startswith("B07m_E_"):
            continue
        reqs = jl(RAW / n / "request_ledger.jsonl")
        wf_cls, wf = {}, defaultdict(list)
        for r in reqs:
            wf[r["workflow_id"]].append(r)
            if r["role"] == "planner":
                wf_cls[r["workflow_id"]] = "short" if r["input_tokens"] < 2000 else "long"
        res = {}
        for c in ("short", "long"):
            ids = [w for w, k in wf_cls.items() if k == c]
            ttft = [r["ttft_ms"] for w in ids for r in wf[w] if r.get("ttft_ms") is not None]
            lat = [(max(r["t_end"] for r in wf[w]) - min(r["t_start"] for r in wf[w])) * 1000 for w in ids]
            res[c] = {"workflows": len(ids), "ttft_p50": pct(ttft, 50), "ttft_p95": pct(ttft, 95),
                      "ttft_p99": pct(ttft, 99), "wf_lat_p50": pct(lat, 50), "wf_lat_p95": pct(lat, 95),
                      "cached_frac": (sum(r["cached_tokens"] for w in ids for r in wf[w])
                                      / max(1, sum(r["input_tokens"] for w in ids for r in wf[w])))}
        per_run[n] = res
    agg = {c: {k: ci([per_run[n][c][k] for n in per_run]) for k in per_run[next(iter(per_run))][c]}
           for c in ("short", "long")}
    return {"per_run": per_run, "mean_over_runs": agg}


def main() -> None:
    TAB.mkdir(parents=True, exist_ok=True)
    outs = {"b09_b02_micro": b02(), "b09_b04_vs_b05": b04_vs_b05(), "b09_layout_apc_factorial": factorial(),
            "b09_real_layouts": real_layouts(), "b09_b07_parts": b07_parts(), "b09_b07_mixed": b07_mixed_classes()}
    for k, v in outs.items():
        (TAB / f"{k}.json").write_text(json.dumps(v, indent=1, sort_keys=True, default=str) + "\n")
    print(json.dumps({k: len(json.dumps(v)) for k, v in outs.items()}))


if __name__ == "__main__":
    main()
