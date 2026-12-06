"""G-T2 (experimental_protocol.md section 7): validate vLLM's prefix-cache counters against the request ledger.

For every run directory given (default: all E1.5 confirmatory runs, read-only), compare the per-run deltas of
vllm:prefix_cache_hits_total / vllm:prefix_cache_queries_total with sum(ledger cached_tokens) / sum(input_tokens).
Pass: |difference| <= 0.02 in every run. Also reports the absolute token agreement of hits vs cached tokens.

  uv run python scripts/e15s_gt2.py [--glob 'results/e1_5s/raw/*/B00_*'] [--out results/e1_5s/tables/gt2_<tag>.json]
"""

from __future__ import annotations

import argparse
import glob
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def check(run: Path) -> dict | None:
    md, led = run / "metrics_delta.json", run / "request_ledger.jsonl"
    if not md.exists() or not led.exists():
        return None
    d = json.loads(md.read_text())["delta"]
    hits, qs = d.get("vllm:prefix_cache_hits_total"), d.get("vllm:prefix_cache_queries_total")
    rows = [json.loads(x) for x in led.read_text().splitlines() if x.strip()]
    ok = [r for r in rows if r["status"] == "ok"]
    cached, inp = sum(r["cached_tokens"] or 0 for r in ok), sum(r["input_tokens"] or 0 for r in ok)
    if not qs or not inp:
        return None
    return {"run": run.name, "counter_ratio": hits / qs, "ledger_ratio": cached / inp, "diff": hits / qs - cached / inp,
            "hits": hits, "cached": cached, "queries": qs, "input": inp, "tok_ratio": hits / cached if cached else None}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--glob", default="results/e1_5/raw/confirm/*")
    ap.add_argument("--out", default=str(ROOT / "results/e1_5s/tables/gt2_e15.json"))
    a = ap.parse_args()
    res = [x for p in sorted(glob.glob(str(ROOT / a.glob))) if (x := check(Path(p)))]
    worst = max(res, key=lambda x: abs(x["diff"]))
    summ = {"runs": len(res), "pass": all(abs(x["diff"]) <= 0.02 for x in res), "max_abs_diff": abs(worst["diff"]),
            "worst_run": worst["run"], "n_over": sum(abs(x["diff"]) > 0.02 for x in res),
            "queries_over_input_median": sorted(x["queries"] / x["input"] for x in res)[len(res) // 2]}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps({"summary": summ, "runs": res}, indent=1) + "\n")
    print(json.dumps(summ, indent=1))


if __name__ == "__main__":
    main()
