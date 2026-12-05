"""Open-loop (B05/B06) per-run metrics and paired policy comparisons (protocol 4, 10; acceptance: gate_e15a.md).

  uv run python scripts/e15_openloop.py runs   --glob 'results/e1_5/raw/pilot/B05t_*'      -> table rows (stdout)
  uv run python scripts/e15_openloop.py compare --glob 'results/e1_5/raw/confirm/B05c_*' --out results/e1_5/tables/b05.json

Goodput = workflows completed within their class SLO (tables/slo.json) per second of the offered period; rejected,
never-admitted and late workflows count as failures. Latency is measured from arrival (includes admission wait).
Run names: <prefix>_<WL>_<policy>[_vK|_<variant>]_s<seed>; the comparison pairs runs by (workload, seed).
"""
import argparse
import glob
import json
import random
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SLO = json.loads((ROOT / "results/e1_5/tables/slo.json").read_text())["slo_s"]


def q(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(p * (len(xs) - 1) + 0.5))] if xs else None


def run_metrics(run: Path) -> dict:
    meta = json.loads((run / "meta.json").read_text())
    a, ol = meta["args"], meta["open_loop"]
    W = [json.loads(x) for x in (run / "workflows.jsonl").read_text().splitlines() if x.strip()]
    per = defaultdict(lambda: {"offered": 0, "completed": 0, "good": 0, "lat": []})
    cap_t = meta["t0"] + a["duration"] + a["drain_cap"]  # finishing after the drain cap counts as incomplete
    for w in W:
        c = per[w["cls"]]
        c["offered"] += 1
        if w.get("status") == "completed" and w["t_end"] <= cap_t:
            lat = w["t_end"] - w["arrival"]
            c["completed"] += 1
            c["lat"].append(lat)
            c["good"] += lat <= SLO[w["cls"]]
    dur = a["duration"]
    out = {"run": run.name, "workload": a["workload"], "policy": a["policy"], "obs": a["obs"],
           "params": a["policy_args"], "seed": a["seed"], "rate": a["rate"],
           "offered": sum(c["offered"] for c in per.values()),
           "goodput": sum(c["good"] for c in per.values()) / dur,
           "throughput": sum(c["completed"] for c in per.values()) / dur,
           "incomplete_pending": ol.get("incomplete_pending"), "rejected": ol.get("rejected"),
           "late_at_cap": len(ol.get("running_at_cap", [])), "sched_overhead_ms_per_decision":
               1000 * ol["overhead_s"] / max(1, ol["decisions"]) if "overhead_s" in ol else None}
    for cls, c in per.items():
        out[f"{cls}_completion"] = c["completed"] / c["offered"] if c["offered"] else None
        out[f"{cls}_slo_att"] = c["good"] / c["offered"] if c["offered"] else None
        out[f"{cls}_p50"], out[f"{cls}_p95"] = q(c["lat"], 0.5), q(c["lat"], 0.95)
    return out


def boot_ci(d, n=10000, seed=1):
    rng = random.Random(seed)
    m = sorted(sum(rng.choice(d) for _ in d) / len(d) for _ in range(n))
    return [m[int(0.025 * n)], m[int(0.975 * n) - 1]]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["runs", "compare"])
    ap.add_argument("--glob", required=True)
    ap.add_argument("--out")
    a = ap.parse_args()
    rows = [run_metrics(Path(p)) for p in sorted(glob.glob(str(ROOT / a.glob) if not a.glob.startswith("/") else a.glob))
            if (Path(p) / "meta.json").exists()]
    if a.cmd == "runs":
        for r in rows:
            print(json.dumps({k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()}))
        return
    res = {"rows": rows, "comparisons": {}}
    by = defaultdict(dict)  # (wl, label) -> seed -> row
    for r in rows:
        label = r["run"].split("_", 2)[2].rsplit("_s", 1)[0]  # e.g. WLA_fixed -> policy label after workload
        by[(r["workload"], label)][r["seed"]] = r
    for wl in sorted({k[0] for k in by}):
        labels = sorted(lb for w, lb in by if w == wl)
        summ = {}
        for lb in labels:
            rs = list(by[(wl, lb)].values())
            summ[lb] = {"n": len(rs), "goodput_mean": sum(x["goodput"] for x in rs) / len(rs),
                        "short_p95_mean": (sum(x["short_p95"] for x in rs if x.get("short_p95") is not None) / len(rs))
                        if all(x.get("short_p95") is not None for x in rs) else None}
        res["comparisons"][wl] = {"summary": summ, "paired_vs": {}}
        ref = [lb for lb in labels if "workflow_aware" in lb]
        for target in ref:
            for other in labels:
                if other == target:
                    continue
                seeds = sorted(set(by[(wl, target)]) & set(by[(wl, other)]))
                if not seeds:
                    continue
                dg = [by[(wl, target)][s]["goodput"] - by[(wl, other)][s]["goodput"] for s in seeds]
                rel = [d / by[(wl, other)][s]["goodput"] if by[(wl, other)][s]["goodput"] else None
                       for d, s in zip(dg, seeds)]
                e = {"seeds": seeds, "goodput_diff": dg, "goodput_diff_mean": sum(dg) / len(dg),
                     "goodput_diff_ci95": boot_ci(dg), "goodput_rel": rel,
                     "sign_test_wins": sum(d > 0 for d in dg)}
                if all(by[(wl, x)][s].get("short_p95") is not None for x in (target, other) for s in seeds):
                    dp = [(by[(wl, target)][s]["short_p95"] - by[(wl, other)][s]["short_p95"]) /
                          by[(wl, other)][s]["short_p95"] for s in seeds]
                    e |= {"short_p95_rel": dp, "short_p95_rel_mean": sum(dp) / len(dp), "short_p95_rel_ci95": boot_ci(dp)}
                res["comparisons"][wl]["paired_vs"][f"{target} vs {other}"] = e
    Path(a.out).write_text(json.dumps(res, indent=1) + "\n")
    print(json.dumps(res["comparisons"], indent=1)[:4000])


if __name__ == "__main__":
    main()
