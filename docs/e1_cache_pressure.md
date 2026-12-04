# E1 B07: Cache Pressure (parts B and D)

Status: **complete.** Part of B07 main (2026-12-04 14:31–15:12 ET, gpu-node-1 against localhost, APC on, 3 runs per configuration). The mechanism analysis is in B08 (`docs/e1_eviction_analysis.md`, `docs/e1_workflow_dependency_analysis.md`). Data: `results/e1/tables/b09_b07_parts.json`; figures 6, 7, 8, 8b, 10 and 10b.

KV pool: 74,592 tokens (4,662 blocks of 16). B uses 2,400-word documents with P2 (≈3,350-token planner prompts). The token-level reuse bound for this workload is 0.623, the fraction reached at 16 concurrent with nothing evicted.

## B: Concurrency beyond capacity (W4, P2, long documents)

| Concurrent workflows | 16 | 24 | 32 |
|---|---|---|---|
| Peak KV use | 0.76 | 1.00 | 1.00 |
| Mean waiting requests | 1.9 | 3.8 | 10.7 |
| Preemptions per run | 0 | 3.7 | 5.7 |
| Cached-token fraction | **0.623** | **0.170** | **0.018** |
| Prefix tokens recomputed per run (bound − cached) | ≈0 | ≈149 k | ≈199 k |
| Workflows/s | 0.835 | 0.462 | 0.408 |
| Workflow latency p50 / p95 (s) | 18.9 / 27.5 | 60.3 / 64.6 | 77.0 / 78.3 |
| TTFT p50 / p95 (s) | 0.28 / 8.1 | 3.36 / 14.0 | 10.05 / 20.9 |
| Server queue time per request (s) | 0.72 | 2.65 | 8.70 |

**There is a throughput cliff.** From 16 to 24 concurrent workflows, throughput falls 45% and median workflow latency rises 3.2×. Prefix reuse collapses from 0.623 to 0.170, and to 0.018 at 32. Adding workflows past the point where the working set fills the pool *lowers* total throughput. The losses are not compute: the GPU stays 98–99% busy. The extra time goes into recomputing prefixes that had been cached moments earlier, and into queueing. Run-to-run spread is below 1%, so the cliff is not noise.

Inferred mechanism (B08): a dependent request waits in the admission queue while its parent's finished blocks are reclaimed for other requests' prefill and decode. 75% of dependent requests lose their prefix at 24 concurrent, and 100% at 32. Preemptions number at most 6 per run and cannot explain ≈150–200 k lost tokens. The engine's `prompt_tokens_recomputed_total` stays at 0 throughout (metrics registry), so this recompute is invisible in vLLM's own counters.

## D: Dependency delay under pressure (W5, P3, 24 concurrent, long documents, half the workflows sharing documents)

| Delay between dependent agents (s) | 0 | 0.5 | 2 | 5 |
|---|---|---|---|---|
| Cached-token fraction | 0.794 | 0.794 | 0.794 | 0.794 |
| Workflows/s | 1.314 | 1.348 | 1.154 | 0.897 |
| Workflow latency p50 (s) | 18.0 | 17.7 | 20.7 | 26.7 |
| GPU busy (%) | 98 | 96 | 83 | 64 |
| Peak KV use | 0.78 | 0.79 | 0.79 | 0.79 |

Under P3 with 50% sharing, the working set stays below the pool (peak 0.79), so **no reuse is lost at any delay up to 5 s**. Delay costs throughput only through GPU idle time (−32% at 5 s), not through eviction. A short delay (0.5 s) slightly *improves* p95 latency (25.2 → 19.1 s) and throughput (+2.6%) by spreading out the dependent prefills.

Part D did not reach the eviction regime. P3 and cross-workflow sharing reduced the footprint enough to keep the pool below 80%. The intended crossing of delay with eviction is therefore **not measured** in E1. B's result shows the eviction trigger is admission-queue wait, not client-side delay (B08), so this matters less than planned. It is recorded as a limitation.

## Design implications

1. **Keep the active working set under the KV pool.** Past that point, a prefix-caching server loses most of its reuse and total throughput drops. Admission control, which caps concurrency by token footprint, is the obvious lever. E1 does not test it; it is in scope for a later E-number only once authorised.
2. **Protect parents' blocks until their dependents are admitted.** Workflow-aware retention (pinning or priority) targets exactly the 75–100% loss in B. Under capacity, the OPT simulation shows no headroom (B08), so retention policy matters **only** under pressure.
3. **Layout and sharing are the cheapest pressure relief.** Part C cut the footprint 3×. Part D with P3 and sharing stayed under capacity at the same 24 concurrent workflows where B overflowed.
