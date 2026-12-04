"""B02 microbenchmark: identical single requests at controlled input lengths under
  noapc  : server started with --no-enable-prefix-caching        (phase noapc)
  cold   : APC on, cache reset immediately before the request    (phase apc)
  warm   : APC on, same prompt sent once before (matching prefix) (phase apc)
  nonmatch: APC on, a different prompt of the same length was cached first (phase apc)
Prompt lengths are calibrated to exact token counts with /tokenize (chat template included). Output length is
fixed (ignore_eos + min_tokens). Writes results/e1/raw/B02_micro_<phase>/micro.jsonl.

  uv run python scripts/microbench.py --phase apc|noapc [--reps 5] [--out-tokens 32] [--mock]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from e1.client import MockClient, VLLMClient  # noqa: E402
from e1.tasks import synthetic_document  # noqa: E402
from e1.telemetry import base_url_from_env, delta, snapshot  # noqa: E402

LENGTHS = (256, 512, 1024, 2048, 3072)
SYS = "You are a careful assistant. Summarise the document in one sentence."


def prompt_of(client, target: int, seed: int) -> tuple[list[dict], int]:
    """Messages whose templated token count is exactly `target` (trim by single words, then pad words)."""
    lo, hi = 1, target * 2
    best = None
    while lo <= hi:  # binary search on word count
        mid = (lo + hi) // 2
        msgs = [{"role": "system", "content": SYS}, {"role": "user", "content": synthetic_document(mid, seed)}]
        n = len(client.tokenize(msgs))
        if n <= target:
            best, lo = (msgs, n), mid + 1
        else:
            hi = mid - 1
    return best


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", required=True, choices=["apc", "noapc"])
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--out-tokens", type=int, default=32)
    ap.add_argument("--mock", action="store_true")
    a = ap.parse_args()
    out = ROOT / "results/e1/raw" / f"B02_micro_{a.phase}{'_mock' if a.mock else ''}"
    out.mkdir(parents=True, exist_ok=True)
    c = MockClient(enable_cache=a.phase == "apc") if a.mock else VLLMClient(base_url_from_env())
    rows = []
    m0 = snapshot(c)

    def send(cond, L, rep, msgs, n_tok):
        g = c.chat(msgs, a.out_tokens, fixed_output=True)
        r = {"phase": a.phase, "cond": cond, "target_len": L, "templated_tokens": n_tok, "rep": rep,
             "prompt_tokens": g.prompt_tokens, "cached_tokens": g.cached_tokens, "completion_tokens": g.completion_tokens,
             "ttft_ms": g.ttft_ms, "e2e_ms": g.e2e_ms, "status": g.status,
             "decode_tok_s": (g.completion_tokens - 1) / ((g.t_end - g.t_first) or 1e-9) if g.t_first and g.completion_tokens else None}
        rows.append(r)
        return r

    for rep in range(a.reps):
        for L in LENGTHS:
            seed = 1000 * rep + L
            msgs, n = prompt_of(c, L, seed)
            if a.phase == "noapc":
                send("noapc", L, rep, msgs, n)
                send("noapc_repeat", L, rep, msgs, n)  # same prompt again: must NOT hit with APC off
                continue
            c.reset_prefix_cache()
            time.sleep(0.2)
            send("cold", L, rep, msgs, n)
            send("warm", L, rep, msgs, n)
            other, n2 = prompt_of(c, L, seed + 7)
            c.reset_prefix_cache()
            time.sleep(0.2)
            send("prime_other", L, rep, other, n2)
            send("nonmatch", L, rep, msgs, n)
    m1 = snapshot(c)
    (out / "micro.jsonl").write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    (out / "metrics_delta.json").write_text(json.dumps(delta(m0, m1), indent=1))
    print(json.dumps({"rows": len(rows), "out": str(out.relative_to(ROOT))}))


if __name__ == "__main__":
    main()
