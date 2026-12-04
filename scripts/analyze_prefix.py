"""Post-hoc token-level prefix analysis for one or more runs (B05/B06/B08).

For every request in results/e1/raw/<run>/request_manifest.jsonl:
  * prompt token ids via /tokenize (same chat template as serving) -> tokens.jsonl (cached; done after the run so
    tokenisation never perturbs timing);
  * LCP with the parent request's prompt, with the parent's prompt+output (P3 decode-reuse check) and with the best
    earlier prompt in the run;
  * reuse bound = floor(min(LCP, len-1)/16)*16 (the most APC can serve at block granularity);
  * shared-context tokens = LCP between this prompt and the same role's prompt with *only* the shared text changed
    is not identifiable in general, so shared tokens are counted as the tokenised length of the shared segment
    (documents + task) standalone — labelled 'shared_segment_tokens'.
Then joins the server-reported cached_tokens from the ledger and replays the run through the APC simulator (LRU
and OPT) at the server's actual block capacity.

  uv run python scripts/analyze_prefix.py RUN [RUN ...] [--mock] [--capacity 4662]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from e1.cache_sim import SimRequest, hit_rate, replay  # noqa: E402
from e1.client import MockClient, VLLMClient  # noqa: E402
from e1.prompts import shared_text  # noqa: E402
from e1.telemetry import base_url_from_env  # noqa: E402

BS = 16


def lcp(a: list[int], b: list[int]) -> int:
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def bound(n_lcp: int, n: int) -> int:
    return (min(n_lcp, n - 1) // BS) * BS


def analyze(run: Path, client, capacity: int) -> dict:
    led = {r["request_id"]: r for r in map(json.loads, (run / "request_ledger.jsonl").read_text().splitlines())}
    man = [json.loads(x) for x in (run / "request_manifest.jsonl").read_text().splitlines()]
    tok_f = run / "tokens.jsonl"
    toks: dict[str, dict] = {}
    if tok_f.exists():
        toks = {r["request_id"]: r for r in map(json.loads, tok_f.read_text().splitlines())}
    with tok_f.open("a") as f:
        for m in man:
            if m["request_id"] in toks:
                continue
            p = client.tokenize(m["messages"])
            full = client.tokenize(m["messages"] + [{"role": "assistant", "content": m["output_text"]}])
            r = {"request_id": m["request_id"], "prompt": p, "with_output": full}
            toks[m["request_id"]] = r
            f.write(json.dumps(r) + "\n")
    tasks = {}
    tf = ROOT / "data/e1/tasks.jsonl"
    if tf.exists():
        tasks = {t["task_id"]: t for t in map(json.loads, tf.read_text().splitlines())}
    order = sorted(led.values(), key=lambda r: r["t_start"])
    rows, seen = [], []
    for r in order:
        p = toks[r["request_id"]]["prompt"]
        par = r.get("parent_request_id")
        lp = lcp(p, toks[par]["prompt"]) if par in toks else 0
        lpo = lcp(p, toks[par]["with_output"]) if par in toks else 0
        best = max((lcp(p, q) for q in seen), default=0)
        t = tasks.get(r["task_id"])
        sh = len(client.tokenize([{"role": "user", "content": shared_text(t)}])) if t else None
        rows.append({"request_id": r["request_id"], "role": r["role"], "layout": r["layout"], "n": len(p),
                     "lcp_parent": lp, "lcp_parent_with_output": lpo, "lcp_best_prior": best,
                     "bound_tokens": bound(best, len(p)), "cached_tokens": r["cached_tokens"],
                     "shared_segment_tokens": sh, "ttft_ms": r["ttft_ms"]})
        seen.append(p)
    sims = [SimRequest(r["request_id"], r["t_start"], r["t_end"], toks[r["request_id"]]["prompt"],
                       toks[r["request_id"]]["with_output"][len(toks[r["request_id"]]["prompt"]):]) for r in order]
    lru, opt = replay(sims, capacity), replay(sims, capacity, policy="opt")
    n = sum(x["n"] for x in rows)
    srv = [x["cached_tokens"] for x in rows if x["cached_tokens"] is not None]
    summ = {"run": run.name, "requests": len(rows), "prompt_tokens": n,
            "server_cached_frac": sum(srv) / n if srv else None,
            "bound_frac": sum(x["bound_tokens"] for x in rows) / n,
            "sim_lru_frac": hit_rate(lru), "sim_opt_frac": hit_rate(opt),
            "sim_agree_server": sum(int(s.cached_tokens == x["cached_tokens"]) for s, x in zip(lru, rows)) / len(rows)}
    (run / "prefix_rows.jsonl").write_text("".join(json.dumps(x) + "\n" for x in rows))
    (run / "prefix_summary.json").write_text(json.dumps(summ, indent=1))
    return summ


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--capacity", type=int, default=4662)
    a = ap.parse_args()
    client = MockClient() if a.mock else VLLMClient(base_url_from_env())
    for r in a.runs:
        print(json.dumps(analyze(ROOT / "results/e1/raw" / r, client, a.capacity)))


if __name__ == "__main__":
    main()
