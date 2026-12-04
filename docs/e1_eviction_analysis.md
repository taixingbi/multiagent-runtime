# E1 B08 — Eviction Analysis (inferred)

vLLM 0.17.1 in this configuration exposes **no eviction events and no per-block telemetry**; the `kv_block_*` histograms are absent (B02). Every eviction statement below is **inferred**, from cached-token counts relative to the token-level bound, together with queue and occupancy gauges. None is a directly observed engine event.

## Evidence

| Long documents, W4, P2 | 16 concurrent | 24 concurrent | 32 concurrent |
|---|---|---|---|
| Peak KV usage | 0.76 | 1.00 | 1.00 |
| Mean waiting requests | 1.9 | 3.8 | 10.7 |
| Preemptions per run | 0 | 3–4 | 5–6 |
| Dependent requests that lost their prefix (cached < 50% of bound) | **0%** | **75%** | **100%** |
| Median TTFT, prefix kept | 247 ms | 214 ms | — |
| Median TTFT, prefix lost | — | 3,254 ms | 9,993 ms |

Reuse distance between client-side requests (uncached tokens admitted by *other* workflows between a parent's end and its child's submission) was below 0.25 of the pool for **all** 4,480 dependent requests. Executors and verifiers were submitted immediately after their parent returned. (`results/e1/tables/reuse_distance.jsonl`)

## Inferred mechanism

The child request reaches the server in time, but it **waits in vLLM's admission queue** (median 3.3–10 s) because the KV pool is full of running requests. When the parent finishes, its blocks join the evictable free list. While the child waits, admitting and decoding other workflows' requests reclaims those blocks, and the child recomputes its prefix when it is finally admitted. Losses occur only when the pool is full (100% peak usage) and the queue is non-empty. Their probability tracks queue wait, not client-side delay. Preemptions are too few (≤6 per run) to explain hundreds of lost prefixes, so eviction of *finished* parents' blocks is the dominant path. This is inferred, because preemption-driven recompute is not separately observable.
