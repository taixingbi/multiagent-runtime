"""Per-run summaries for E1.5 (protocol section 4-5). Pure post-processing of results/e1_5/raw/<stage>/<run>/.

  uv run python scripts/e15_analyze.py [--stage pilot|confirm|diag|all] [--runs NAME ...] [--mock]

Writes results/e1_5/tables/run_summary_<stage>.jsonl (one row per run). Event-derived fields are present only for
runs recorded with --kv-events. Evidence tiers (protocol 5):
  M  client timings, cached_tokens, preemptions counter, KV events (after G-T validation)
  D  steady-state throughput, lost/re-stored tokens, parent-prefix eviction timing (event x ledger join)
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from e1.stats import pct

RES = ROOT / "results/e1_5"
BLOCK = 16


def jl(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []


def steady_state(wfs: list[dict], c: int) -> dict:
    """Closed loop: window from the c-th completion to the last workflow pick-up (all slots busy throughout)."""
    done = sorted(w["t_end"] for w in wfs if w.get("status") == "completed")
    if not done:
        return {"ss_window_s": None, "ss_wf_per_s": None}
    t_a = done[min(c, len(done)) - 1]
    t_b = max(w["arrival"] for w in wfs)
    n = sum(1 for t in done if t_a < t <= t_b)
    win = t_b - t_a
    return {"ss_window_s": win if win > 0 else None, "ss_completions": n,
            "ss_wf_per_s": n / win if win > 5 else None}


def kv_series(run: Path) -> dict:
    ts = jl(run / "metrics_ts.jsonl")
    kv = [r["vllm:kv_cache_usage_perc"] for r in ts if r.get("vllm:kv_cache_usage_perc") is not None]
    wt = [r["vllm:num_requests_waiting"] for r in ts if r.get("vllm:num_requests_waiting") is not None]
    rn = [r["vllm:num_requests_running"] for r in ts if r.get("vllm:num_requests_running") is not None]
    return {"kv_max": max(kv, default=None), "kv_mean": sum(kv) / len(kv) if kv else None,
            "kv_frac_ge_095": sum(k >= 0.95 for k in kv) / len(kv) if kv else None,
            "waiting_mean": sum(wt) / len(wt) if wt else None, "waiting_max": max(wt, default=None),
            "running_mean": sum(rn) / len(rn) if rn else None, "metrics_samples": len(ts)}


def gpu(run: Path) -> dict:
    p = run / "gpu.csv"
    if not p.exists():
        return {}
    rows = list(csv.reader(p.read_text().splitlines()[1:]))
    u = [float(r[1]) for r in rows if len(r) > 1 and r[1].strip().replace(".", "", 1).isdigit()]
    return {"gpu_util_mean": sum(u) / len(u) if u else None, "gpu_samples": len(u)}


def server(run: Path) -> dict:
    d = json.loads((run / "metrics_delta.json").read_text())["delta"] if (run / "metrics_delta.json").exists() else {}
    g = lambda k: d.get(k)

    def mean(h):
        s, n = g(f"vllm:{h}_sum"), g(f"vllm:{h}_count")
        return s / n * 1000 if s is not None and n else None

    return {"preemptions": g("vllm:num_preemptions_total"), "srv_queue_ms": mean("request_queue_time_seconds"),
            "srv_prefill_ms": mean("request_prefill_time_seconds"), "srv_decode_ms": mean("request_decode_time_seconds"),
            "srv_prefix_hits": g("vllm:prefix_cache_hits_total"), "srv_prefix_queries": g("vllm:prefix_cache_queries_total"),
            "kv_lifetime_mean_s": (mean("kv_block_lifetime_seconds") or 0) / 1000 or None,
            "kv_idle_before_evict_mean_s": (mean("kv_block_idle_before_evict_seconds") or 0) / 1000 or None,
            "kv_lifetime_n": g("vllm:kv_block_lifetime_seconds_count"),
            "kv_idle_before_evict_n": g("vllm:kv_block_idle_before_evict_seconds_count")}


def events(run: Path, pool_blocks: int | None) -> dict:
    """KV event consistency (protocol 6.2) and directly measured re-stores (recompute after eviction)."""
    rows = jl(run / "kv_events.jsonl")
    if not rows:
        return {}
    cached: set = set()
    ever_removed: set = set()
    stored = removed = restored = cleared = 0
    peak = 0
    removed_while_absent = 0
    for r in rows:
        for e in r["ev"]:
            if e[0] == "S":
                for h in e[1]:
                    stored += 1
                    if h in ever_removed:
                        restored += 1
                    cached.add(h)
            elif e[0] == "R":
                for h in e[1]:
                    removed += 1
                    if h not in cached:
                        removed_while_absent += 1
                    cached.discard(h)
                    ever_removed.add(h)
            elif e[0] == "C":
                cleared += 1
                cached.clear()
                ever_removed.clear()
        peak = max(peak, len(cached))
    return {"ev_stored": stored, "ev_removed": removed, "ev_restored": restored, "ev_cleared": cleared,
            "ev_restored_tokens": restored * BLOCK, "ev_cached_peak_blocks": peak,
            "ev_peak_le_pool": None if pool_blocks is None else peak <= pool_blocks,
            "ev_removed_unknown_hash": removed_while_absent}


def parent_eviction_join(run: Path, detail: list | None = None) -> dict:
    """For each dependent request: the parent's cached prefix blocks it could reuse (by token-chain hash), and
    whether any of them was BlockRemoved (a) between parent end and child submission, (b) while the child waited
    (child submission .. child first token). Directly measured from events + ledger + token ids (tier D)."""
    evs, toks = jl(run / "kv_events.jsonl"), {r["request_id"]: r["tokens"] for r in jl(run / "tokens.jsonl")}
    led = {r["request_id"]: r for r in jl(run / "request_ledger.jsonl")}
    if not evs or not toks:
        return {}
    chain: dict = {}  # (parent_hash, tuple(16 tokens)) -> hash
    removed_at: dict = defaultdict(list)  # hash -> [recv_t]
    for r in evs:
        for e in r["ev"]:
            if e[0] == "S":
                par, ids = e[2], e[3]
                for i, h in enumerate(e[1]):
                    chain[(par, tuple(ids[i * BLOCK:(i + 1) * BLOCK]))] = h
                    par = h
            elif e[0] == "R":
                for h in e[1]:
                    removed_at[h].append(r["recv_t"])

    def hashes(t: list[int]) -> list:
        out, par = [], None
        for i in range(len(t) // BLOCK):
            h = chain.get((par, tuple(t[i * BLOCK:(i + 1) * BLOCK])))
            if h is None:
                break
            out.append(h)
            par = h
        return out

    n = before = queued = intact = 0
    for rid, r in led.items():
        p = r.get("parent_request_id")
        if not p or p not in led or rid not in toks or p not in toks or r.get("t_first") is None:
            continue
        a, b = toks[p], toks[rid]
        lcp = next((i for i, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), min(len(a), len(b)))
        shared = hashes(b[: (lcp // BLOCK) * BLOCK])
        if not shared:
            continue
        n += 1
        pe, cs, cf = led[p]["t_end"], r["t_start"], r["t_first"]
        ts = [t for h in shared for t in removed_at.get(h, ())]
        if any(pe <= t < cs for t in ts):
            before += 1
            outcome = "before"
        elif any(cs <= t < cf for t in ts):
            queued += 1
            outcome = "queued"
        else:
            intact += 1
            outcome = "intact"
        if detail is not None:  # per-request records for the H2a predictor (scripts/e15_h2a.py)
            detail.append({"rid": rid, "parent": p, "outcome": outcome, "shared_blocks": len(shared)})
    return {"dep_joined": n, "dep_evicted_before_submit": before, "dep_evicted_while_queued": queued,
            "dep_prefix_intact": intact}


def summarize(run: Path) -> dict:
    meta = json.loads((run / "meta.json").read_text())
    a = meta["args"]
    led, wfs = jl(run / "request_ledger.jsonl"), jl(run / "workflows.jsonl")
    ok = [r for r in led if r["status"] == "ok"]
    comp = [w for w in wfs if w.get("status") == "completed"]
    lat = [w["latency_s"] for w in comp]
    ttft = [r["ttft_ms"] for r in ok if r["ttft_ms"] is not None]
    inp = sum(r["input_tokens"] or 0 for r in ok)
    cached = sum(r["cached_tokens"] or 0 for r in ok)
    t0 = min((w["arrival"] for w in wfs), default=None)
    t1 = max((w["t_end"] for w in comp), default=None)
    pool = None
    cc = meta.get("cache_config_info", "")
    if 'num_gpu_blocks="' in cc:
        pool = int(cc.split('num_gpu_blocks="')[1].split('"')[0])
    elif len(cc) == 400 and meta["name"].startswith(("GT", "B01p_")):
        # runs before the meta fix stored a truncated cache_config_info; S-orig/S-obs pool is 4,662 blocks
        # (vLLM log "GPU KV cache size: 74,592 tokens" at 18:41:30 ET, unchanged from E1)
        pool = 4662
    row = {"run": meta["name"], "stage": meta["stage"], "workload": meta["workload"], "loop": a["loop"],
           "concurrency": a["concurrency"], "n_workflows": len(wfs), "completed": len(comp),
           "stagger": a["stagger"], "gap_s": a["gap"], "doc_words": meta["doc_words"], "out_tokens": a["out_tokens"],
           "policy": a["policy"], "obs": a["obs"], "seed": a["seed"], "pool_blocks": pool,
           "requests": len(led), "failed_requests": len(led) - len(ok),
           "makespan_wf_per_s": len(comp) / (t1 - t0) if comp and t1 > t0 else None,
           "wf_lat_p50": pct(lat, 50), "wf_lat_p95": pct(lat, 95), "wf_lat_p99": pct(lat, 99),
           "ttft_p50": pct(ttft, 50), "ttft_p95": pct(ttft, 95), "ttft_p99": pct(ttft, 99),
           "itl_mean_ms": pct([r["itl_mean_ms"] for r in ok if r.get("itl_mean_ms")], 50),
           "itl_p99_ms": pct([r["itl_p99_ms"] for r in ok if r.get("itl_p99_ms")], 99),
           "input_tokens": inp, "cached_tokens": cached, "cached_frac": cached / inp if inp else None,
           "computed_prefill_tok_s": (inp - cached) / (t1 - t0) if comp and t1 > t0 else None,
           "decode_tok_s": sum(r["output_tokens"] or 0 for r in ok) / (t1 - t0) if comp and t1 > t0 else None,
           "wall_s": meta["wall_s"], "kv_events_meta": meta.get("kv_events")}
    for role in ("planner", "executor", "verifier"):
        row[f"ttft_p50_{role}"] = pct([r["ttft_ms"] for r in ok if r["role"] == role and r["ttft_ms"] is not None], 50)
    for cls in sorted({w["cls"] for w in comp}):
        cl = [w["latency_s"] for w in comp if w["cls"] == cls]
        row[f"wf_lat_p95_{cls}"], row[f"wf_lat_p50_{cls}"], row[f"completed_{cls}"] = pct(cl, 95), pct(cl, 50), len(cl)
    if a["loop"] == "closed":
        row |= steady_state(wfs, a["concurrency"])
    row |= kv_series(run) | gpu(run) | server(run) | events(run, pool) | parent_eviction_join(run)
    return row


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", default="all", choices=["pilot", "confirm", "diag", "all"])
    ap.add_argument("--runs", nargs="*")
    ap.add_argument("--mock", action="store_true")
    a = ap.parse_args()
    stages = ["pilot", "confirm", "diag"] if a.stage == "all" else [a.stage]
    out_dir = RES / ("_mock/tables" if a.mock else "tables")
    out_dir.mkdir(parents=True, exist_ok=True)
    for st in stages:
        base = RES / "_mock" if a.mock else RES / "raw" / st
        runs = sorted(p for p in base.glob("*") if (p / "meta.json").exists()
                      and (a.mock or json.loads((p / "meta.json").read_text())["stage"] == st))
        if a.runs:
            runs = [p for p in runs if p.name in a.runs]
        rows = [summarize(p) for p in runs]
        if a.mock:
            rows = [r for r in rows if r["stage"] == st]
        (out_dir / f"run_summary_{st}.jsonl").write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
        print(json.dumps({"stage": st, "runs": len(rows)}))


if __name__ == "__main__":
    main()
