"""B08 workflow-dependency analysis: for every dependent request (executor/verifier), measure the gap since its
parent ended (seconds) and the reuse distance (uncached prompt tokens + generated tokens of all OTHER requests that
started in between), and relate them to whether the reusable prefix was actually served from cache.
Inputs: request_ledger.jsonl + prefix_rows.jsonl (analyze_prefix.py). Output: results/e1/tables/reuse_distance.jsonl.
Labels: 'lost' = server cached < 50% of the token-level reuse bound (inferred eviction; vLLM exposes no eviction events).

  uv run python scripts/reuse_distance.py
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
POOL = 74592


def jl(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()]


def main() -> None:
    out = []
    for run in sorted((ROOT / "results/e1/raw").glob("B07*")):
        if not (run / "prefix_rows.jsonl").exists():
            continue
        led = {r["request_id"]: r for r in jl(run / "request_ledger.jsonl")}
        pr = {r["request_id"]: r for r in jl(run / "prefix_rows.jsonl")}
        order = sorted(led.values(), key=lambda r: r["t_start"])
        for r in order:
            par = led.get(r.get("parent_request_id") or "")
            if not par or r["role"] == "planner":
                continue
            lo, hi = par["t_end"], r["t_start"]
            between = [x for x in order if lo <= x["t_start"] < hi and x["workflow_id"] != r["workflow_id"]]
            dist = sum((x["input_tokens"] or 0) - (x["cached_tokens"] or 0) + (x["output_tokens"] or 0) for x in between)
            bound = pr[r["request_id"]]["bound_tokens"]
            cached = r["cached_tokens"] or 0
            out.append({"run": run.name, "role": r["role"], "gap_s": hi - lo, "reuse_distance_tokens": dist,
                        "dist_over_pool": dist / POOL, "bound_tokens": bound, "cached_tokens": cached,
                        "lost": bound > 0 and cached < 0.5 * bound, "intentional_gap_s": r["gap_s"]})
    p = ROOT / "results/e1/tables/reuse_distance.jsonl"
    p.write_text("".join(json.dumps(x) + "\n" for x in out))
    print(json.dumps({"dependent_requests": len(out), "out": str(p.relative_to(ROOT))}))


if __name__ == "__main__":
    main()
