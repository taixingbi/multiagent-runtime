# E1 B08 — Cache Reuse Analysis

Status: done (2026-12-04 15:59–16:10 ET). Inputs: every valid run of B04–B07 (120 runs). Prompts were re-tokenized post hoc with the serving tokenizer via `/tokenize` on gpu-node-1. Outputs: `results/e1/analyze_prefix.jsonl`, `results/e1/raw/<run>/prefix_rows.jsonl`, `tokens.jsonl`.

Definitions (`scripts/analyze_prefix.py`):

- **bound**: for each request, the longest token-level common prefix with any earlier prompt in the run, rounded down to whole 16-token blocks and capped at n−1. This is the most automatic prefix caching (APC) could serve.
- **server**: `cached_tokens` as reported by vLLM.
- **simLRU / simOPT**: replay of the run's token sequences through a block-level prefix cache with the server's 4,662-block capacity, using LRU or a perfect-future-knowledge (Belady) policy. **These are simulations.**

## Measured reuse versus available reuse (fraction of all input tokens; mean over runs)

| Configuration | Server | Bound | Sim LRU | Sim OPT | Per-request sim/server agreement |
|---|---|---|---|---|---|
| B05 P0, W2, documents of 300 / 1,200 / 2,400 words | 0.292 / 0.111 / 0.061 | same | same | same | 1.000 |
| B06 P1 / P2, W2 (synthetic) | 0.577 / 0.588 | same | same | same | 1.000 |
| B06 P3, W2 (synthetic) | 0.647 | **0.627** | 0.648 | 0.648 | 0.843 |
| B06 W6 fork/join, P3 | 0.776 | 0.764 | 0.776 | 0.776 | 0.950 |
| B07 A, concurrency 1–16 | 0.588 | 0.588 | 0.588 | 0.588 | 0.98–1.00 |
| B07 C, shared fraction 0–0.9 | 0.590 → 0.852 | same | same | same | 0.99 |
| B07 B, long documents, 16 concurrent | 0.623 | 0.623 | 0.623 | 0.623 | 0.993 |
| **B07 B, long documents, 24 concurrent** | **0.170** | 0.623 | 0.623 | 0.623 | 0.500 |
| **B07 B, long documents, 32 concurrent** | **0.018** | 0.623 | 0.623 | 0.623 | 0.319 |
| B04 / B06 no-cache arms | 0.000 | 0.11–0.63 | — | — | — (all recomputed by design) |

## Findings

1. **Below capacity, native APC captures all available reuse.** Server reuse equals the token-level bound in every configuration that does not exhaust the KV pool, and the LRU replay matches the server request by request. A perfect-future-knowledge retention policy finds no extra reuse here (OPT = LRU). Where the working set fits, a retention policy has **no headroom**.
2. **Reuse is set by prompt organization, not by caching.** The available reuse ranges from 0.06 (P0, long documents) to 0.85 (shared documents). Changing the layout (P0 → P1–P3) raised it 5–6× (B06), and APC realized all of it.
3. **P3 reuses decode-phase KV.** Under P3, server reuse (0.647) exceeds the prompt-to-prompt bound (0.627). That is only possible if the next agent reuses KV blocks written while the previous agent was *generating*. Replay that includes generated tokens reproduces the server value (0.648). Re-tokenizing the output therefore reproduces the generated token IDs at least up to full-block boundaries in most requests: native vLLM gets RelayCaching-style decode reuse for free when the transcript is append-only.
4. **Above capacity, reuse collapses: the measured headroom.** With long documents at 24 or 32 concurrent workflows, 0.623 of input tokens were reusable but only 0.170 and 0.018 were reused. **45–60% of all prompt tokens were recomputed although their prefix had been cached shortly before.** The block-level simulator does not reproduce this, because it ignores blocks held by running requests and the admission queue. Its pressure-regime predictions are **not validated** and are not used.
5. The "warm" B05 arms show server reuse 0.995 against a bound of 0.111, because the warm-up pass is outside the analysed trace. This is expected and not an anomaly.
