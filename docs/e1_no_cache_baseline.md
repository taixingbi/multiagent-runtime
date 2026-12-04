# E1 B04: No-Cache Baseline (APC off) and Comparison with B05

Status: **complete.** Measured 2026-12-04 15:28–15:35 ET on gpu-node-1 against localhost, on a server restarted with automatic prefix caching (APC) off (E-D14). Analysed in B09 (`scripts/b09_stats.py` → `results/e1/tables/b09_b04_vs_b05.json`).

Setup: the same as B05, except that the server has APC off. P0 layout; 12 synthetic workflows per run, run one at a time; 64 fixed output tokens; three repetitions with distinct documents. The real-task arm has 120 tasks (60 GSM8K and 60 HotpotQA), JSON-schema outputs, and 8 concurrent workflows. Each run is one unit of replication. The CIs below are percentile bootstraps over runs (n = 3 per arm) of the APC-on minus APC-off difference. They are narrow because run-to-run variation is below 1%.

## Performance: APC off (B04) vs APC on, cold (B05)

| Workload | Metric | APC off | APC on | On − off [95% CI] | Ratio |
|---|---|---|---|---|---|
| W2 P→E→V | cached-token fraction | 0.000 | 0.111 | +0.111 | |
| W2 | TTFT p50 (ms) | 406 | 350 | −56 [−57, −54] | 0.86 |
| W2 | server prefill (ms) | 396 | 350 | −46 [−48, −43] | 0.88 |
| W2 | server decode (ms) | 1,266 | 1,266 | 0.0 [−1.9, +1.9] | 1.00 |
| W2 | workflow latency p50 (ms) | 5,010 | 4,863 | −147 [−161, −134] | 0.97 |
| W2 | workflows/s | 0.200 | 0.205 | +0.005 | 1.03 |
| W1 single agent | TTFT p50 (ms) | 367 | 346 | −21 [−22, −19] | 0.94 |
| W1 | workflow latency p50 (ms) | 1,632 | 1,609 | −22 [−24, −20] | 0.99 |

**Finding.** Under the original layout (P0), APC saves **3% of W2 workflow time and 14% of TTFT**. What it reuses is the ≈205-token role template that same-role requests share across workflows (B05). Decode time is identical with APC on and off. Decode is 3 × 1,266 ms of the 5,010 ms workflow, which is why caching the prefill moves the total so little.

## Correctness: is the output the same with APC on and off?

The 120 real W2 P0 tasks were run with APC off (B04) and on (B05), at temperature 0 with pinned sampling.

| | APC off | APC on |
|---|---|---|
| Final-answer accuracy | 0.658 | 0.667 |
| Tasks fixed / broken by APC (McNemar, exact) | 1 / 0, p = 1.0 | |
| Paired difference [95% CI] | +0.008 [0.000, +0.025] | |
| Identical final answers | 118 / 120 | |

APC does not change correctness. The two answers that differ come from numerical non-determinism: cached and recomputed KV, and different batch composition, give slightly different fp16 logits, so a greedy decode can diverge late in the output. This is expected for vLLM at T = 0 and is not a caching error.

## Implication

Under P0, caching is nearly irrelevant to workflow latency. Its value depends on the prompt layout (B06, `docs/e1_shared_prefix_organization.md`) and on not evicting under load (B07/B08).
