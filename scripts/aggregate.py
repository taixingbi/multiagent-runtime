"""Aggregate E1 runs into analysis tables (B09 input). Idempotent; reads only result files.

  uv run python scripts/aggregate.py [--mock]

Per run (results/e1/raw/<run>/ with meta.json):
  * scores.jsonl (real-task runs): final answer (MAFB rule), correctness, role adherence, verifier effect
  * one row in results/e1/tables/run_summary.{jsonl,csv}
Program-level (authorization section 18):
  * results/e1/request_ledger.jsonl    all requests with run name (no prompt text; committed)
  * results/e1/request_manifest.jsonl  exact messages + outputs (contains task text; git-ignored like data/e1)
Mock runs (--mock) read results/e1/raw/_mock/ and write to results/e1/_mock/ only.

Metric definitions are in docs/e1_metrics_registry.md.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from e1 import roles
from e1.evaluate import adherence, load_references, score, verifier_effect
from e1.stats import summary


def jl(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []


def hist_mean(d: dict, name: str) -> float | None:
    s, c = d.get(f"{name}_sum"), d.get(f"{name}_count")
    return s / c if s is not None and c else None


def score_run(run: Path, refs: dict, tasks: dict) -> list[dict]:
    rows = []
    for w in jl(run / "workflows.jsonl"):
        outs = w.get("outputs") or {}
        t = tasks.get(w["task_id"], {})
        if t.get("synthetic", True) or w["task_id"] not in refs or "executor" not in outs:
            continue
        gold, dom = refs[w["task_id"]]["answer"], t["domain"]
        ans, term = roles.final_answer(outs)
        cand, _ = roles.parse("executor", outs["executor"] if isinstance(outs["executor"], str) else outs["executor"][0])
        cand_ans = cand["answer"] if cand else None
        fin, cs = score(dom, ans, gold), score(dom, cand_ans, gold)
        ver = roles.parse("verifier", outs["verifier"])[0] if "verifier" in outs else None
        rows.append({"task_id": w["task_id"], "domain": dom, "workflow_id": w["workflow_id"], "final_answer": ans,
                     "termination": term, "correct": fin["correct"], "f1": fin["f1"],
                     "candidate_correct": cs["correct"], "decision": ver["decision"] if ver else None,
                     "verifier_effect": verifier_effect(cs["correct"], fin["correct"], ver["decision"]) if ver else None,
                     "adherence": {r: adherence(r, outs[r]) for r in ("planner", "executor", "verifier")
                                   if isinstance(outs.get(r), str)}})
    (run / "scores.jsonl").write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    return rows


def gpu_stats(p: Path) -> dict:
    if not p.exists():
        return {}
    util, temp, mem = [], [], []
    for i, line in enumerate(p.read_text().splitlines()):
        parts = [x.strip() for x in line.split(",")]
        if i == 0 or len(parts) < 5:
            continue
        try:
            util.append(float(parts[1]))
            mem.append(float(parts[2]))
            temp.append(float(parts[4]))
        except ValueError:
            continue
    return {"gpu_util_mean": sum(util) / len(util) if util else None, "gpu_mem_mib_max": max(mem, default=None),
            "gpu_temp_max": max(temp, default=None), "gpu_samples": len(util)}


def ts_stats(p: Path) -> dict:
    rows = [r for r in jl(p) if "error" not in r]
    kv = [r["vllm:kv_cache_usage_perc"] for r in rows if r.get("vllm:kv_cache_usage_perc") is not None]
    wt = [r["vllm:num_requests_waiting"] for r in rows if r.get("vllm:num_requests_waiting") is not None]
    return {"kv_usage_mean": sum(kv) / len(kv) if kv else None, "kv_usage_max": max(kv, default=None),
            "waiting_mean": sum(wt) / len(wt) if wt else None, "metrics_samples": len(rows)}


def summarize(run: Path, scores: list[dict]) -> dict:
    meta = json.loads((run / "meta.json").read_text())
    a = meta["args"]
    led = jl(run / "request_ledger.jsonl")
    ok = [r for r in led if r["status"] == "ok"]
    md = json.loads((run / "metrics_delta.json").read_text()).get("delta", {}) if (run / "metrics_delta.json").exists() else {}
    wf: dict[str, list[dict]] = {}
    for r in ok:
        wf.setdefault(r["workflow_id"], []).append(r)
    wf_lat = [(max(x["t_end"] for x in v) - min(x["t_start"] for x in v)) * 1000 for v in wf.values()]
    inp = sum(r["input_tokens"] or 0 for r in ok)
    cached = sum(r["cached_tokens"] or 0 for r in ok)
    wall = meta.get("wall_s") or None
    cfg = meta.get("server_cache_config") or {}
    row = {"run": meta["name"], "block": meta["name"].split("_")[0], "workload": a["workload"], "layout": a["layout"],
           "tasks": a["tasks"], "concurrency": a["concurrency"], "seed": a["seed"], "doc_words": a.get("doc_words"),
           "shared_fraction": a.get("shared_fraction") if a["workload"] == "W5" else None, "gap_s": a.get("gap"),
           "warm": a.get("warm"), "server_apc": cfg.get("enable_prefix_caching"),
           "burst": a.get("burst") or None, "burst_gap": a.get("burst_gap") or None,
           "doc_words_mix": a.get("doc_words_mix"),
           "requests": len(led), "failed": len(led) - len(ok),
           "warmup_requests": len(jl(run / "warmup" / "request_ledger.jsonl")),
           "timeouts": sum(1 for r in led if r["error"] and "Timeout" in r["error"]),
           "input_tokens": inp, "output_tokens": sum(r["output_tokens"] or 0 for r in ok), "cached_tokens": cached,
           "token_cached_frac": cached / inp if inp else None,
           "request_hit_rate": sum(1 for r in ok if (r["cached_tokens"] or 0) > 0) / len(ok) if ok else None,
           "wall_s": wall, "req_per_s": len(ok) / wall if wall else None, "wf_per_s": len(wf) / wall if wall else None,
           "srv_queue_ms": _ms(hist_mean(md, "vllm:request_queue_time_seconds")),
           "srv_prefill_ms": _ms(hist_mean(md, "vllm:request_prefill_time_seconds")),
           "srv_decode_ms": _ms(hist_mean(md, "vllm:request_decode_time_seconds")),
           "preemptions": md.get("vllm:num_preemptions_total"),
           "srv_prefix_hit_frac": (md["vllm:prefix_cache_hits_total"] / md["vllm:prefix_cache_queries_total"])
           if md.get("vllm:prefix_cache_queries_total") else None,
           **gpu_stats(run / "gpu.csv"), **ts_stats(run / "metrics_ts.jsonl")}
    for k, v in summary([r["ttft_ms"] for r in ok]).items():
        row[f"ttft_{k}"] = v
    for k, v in summary(wf_lat).items():
        row[f"wf_lat_{k}"] = v
    for role in ("planner", "executor", "verifier"):
        row[f"ttft_mean_{role}"] = summary([r["ttft_ms"] for r in ok if r["role"] == role])["mean"]
        rr = [r for r in ok if r["role"] == role]
        ri = sum(r["input_tokens"] or 0 for r in rr)
        row[f"cached_frac_{role}"] = sum(r["cached_tokens"] or 0 for r in rr) / ri if ri else None
    if scores:
        row["accuracy"] = sum(s["correct"] for s in scores) / len(scores)
        row["n_scored"] = len(scores)
        row["json_only_rate"] = sum(all(v["json_only"] for v in s["adherence"].values()) for s in scores) / len(scores)
        row["role_ok_rate"] = sum(all(v["role_ok"] for v in s["adherence"].values()) for s in scores) / len(scores)
        for e in ("kept_correct", "fixed", "broke", "kept_wrong", "rejected_correct", "rejected_wrong"):
            row[f"veff_{e}"] = sum(1 for s in scores if s["verifier_effect"] == e)
    return row


def _ms(x: float | None) -> float | None:
    return None if x is None else x * 1000


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mock", action="store_true")
    a = ap.parse_args()
    raw = ROOT / "results/e1/raw" / ("_mock" if a.mock else "")
    out = ROOT / "results/e1" / ("_mock" if a.mock else "")
    (out / "tables").mkdir(parents=True, exist_ok=True)
    refs = load_references(ROOT / "data/e1/references.jsonl")
    tasks = {t["task_id"]: t for t in jl(ROOT / "data/e1/tasks.jsonl")}
    runs = sorted(p.parent for p in raw.glob("*/meta.json"))
    rows, led_all, man_all = [], [], []
    for run in runs:
        sc = score_run(run, refs, tasks)
        rows.append(summarize(run, sc))
        led_all += [{"run": run.name, **r} for r in jl(run / "request_ledger.jsonl")]
        man_all += [{"run": run.name, **r} for r in jl(run / "request_manifest.jsonl")]
    (out / "request_ledger.jsonl").write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in led_all))
    (out / "request_manifest.jsonl").write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in man_all))
    (out / "tables/run_summary.jsonl").write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    keys = sorted({k for r in rows for k in r})
    with (out / "tables/run_summary.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)
    print(json.dumps({"runs": len(rows), "requests": len(led_all), "out": str(out.relative_to(ROOT))}))


if __name__ == "__main__":
    main()
