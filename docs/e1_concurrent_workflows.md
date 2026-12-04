# E1 B07: Concurrent Workflows (parts A, C, E, F)

Status: **complete.** B07 main ran 2026-12-04 14:31–15:12 ET on gpu-node-1 against localhost, with APC on and the original server. It is 54 runs in 18 configurations × 3 seeds (21, 22 and 23), frozen from the pilot (E-D13). Pilot runs are excluded from every table and figure. This document covers the workloads that stay below KV capacity. Parts B and D, the over-capacity ones, are in `docs/e1_cache_pressure.md`. Data: `results/e1/tables/b09_b07_parts.json` and `b09_b07_mixed.json`; figures 6–11.

All runs use 32 workflows (48 in D), the P2 layout, 64 fixed output tokens per request and `/reset_prefix_cache` before each run. Values are means over the 3 runs. Run-to-run spread is below 1% unless stated.

## A: Concurrency curve (W4 independent P→E→V workflows, 1,200-word documents)

| Concurrent workflows | Workflows/s | Workflow latency p50 / p95 (s) | TTFT p50 / p95 (ms) | Peak KV use | Server queue (ms) | Cached fraction |
|---|---|---|---|---|---|---|
| 1 | 0.228 | 4.39 / 4.40 | 111 / 395 | 0.03 | 0 | 0.588 |
| 4 | 0.656 | 6.10 / 6.13 | 274 / 1,163 | 0.11 | 4 | 0.588 |
| 8 | 0.954 | 8.39 / 9.62 | 309 / 1,439 | 0.22 | 51 | 0.588 |
| 16 | 1.232 | 12.85 / 16.97 | 338 / 4,334 | 0.43 | 320 | 0.588 |

- **Batching gives 5.4× throughput from 1 to 16 workflows, and latency grows 2.9×.** Output token rate rises from ≈44 to ≈237 tokens/s.
- **Reuse is unchanged at 0.588**, the same as with one workflow at a time in B06. Below 43% KV use nothing is evicted.
- The GPU is 97–99% busy in every A run. Beyond 8 workflows the gain flattens (0.95 → 1.23 workflows/s for 2× concurrency), and p95 TTFT grows 3× as prefills queue behind decodes.

## C: Cross-workflow sharing (W5, 8 concurrent workflows; fraction of workflows sharing one document set)

| Shared fraction | 0 | 0.25 | 0.5 | 0.75 | 0.9 |
|---|---|---|---|---|---|
| Cached fraction | 0.590 | 0.656 | 0.720 | 0.785 | 0.852 |
| Workflows/s | 0.940 | 1.035 | 1.134 | 1.260 | 1.403 |
| Workflow latency p50 (s) | 8.53 | 7.70 | 7.00 | 6.29 | 5.62 |
| Peak KV use | 0.22 | 0.18 | 0.15 | 0.11 | 0.07 |

Sharing a document set across workflows adds reuse almost linearly (+0.29 from 0 to 0.9) and **+49% throughput**. It also shrinks the KV footprint 3×, because shared blocks are held once. TTFT p50 rises slightly (309 → 480 ms) while p95 falls (1,339 → 733 ms). More requests reach prefill at the same time, but there is less work to prefill.

## E: Mixed short and long documents (W4, 16 concurrent; half 300-word, half 2,400-word)

| Class | Workflows per run | TTFT p50 / p95 / p99 (ms) | Workflow latency p50 / p95 (s) |
|---|---|---|---|
| 300-word | 16 | 378 / 4,061 / 5,956 | 13.41 / 17.27 |
| 2,400-word | 16 | 367 / 4,785 / 6,298 | 13.59 / 17.71 |

Overall: 1.17 workflows/s, peak KV use 0.47, 0 preemptions.

**There is no size isolation.** Short-document workflows have 5× smaller prompts (≈690 vs ≈3,350 planner tokens), yet see 85% of the long class's p95 TTFT and the same workflow latency. All 16 workflows start together, so short planners are prefilled behind long ones in the same scheduling steps. The waits are visible in the per-workflow trace: first-request TTFT runs from 1.1 to 6.7 s in submission order, whatever the class. Decode then runs at the batch rate for everyone. vLLM's default scheduler (FCFS, chunked prefill) gives short workflows no priority. This is a scheduling target for later experiments, not something E1 changes.

## F: Bursty arrivals (W4, bursts of 16 workflows every 5 s)

1.035 workflows/s, workflow latency p50 12.81 s, p95 12.95 s, TTFT p95 5.47 s, peak KV 0.43, mean GPU use 82%.

The latency within a burst matches A at 16 concurrent. Throughput is 16% lower than A at 16, because the GPU sits partly idle between bursts (82% vs 98%).

## Summary

Below KV capacity, concurrency is bounded by batched decode compute, not by cache. Reuse stays at the single-workflow value, and nothing is evicted. The levers that work are reuse across workflows (C) and keeping the GPU fed (F). Tail latency follows arrival order, not request size (E).
