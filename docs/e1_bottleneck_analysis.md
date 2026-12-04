# E1 B09: Bottleneck Analysis

Status: **complete (B09, 2026-12-04).** The source is vLLM's per-request server histograms (queue, prefill and decode time), averaged per run (`results/e1/tables/run_summary.jsonl`, `srv_*_ms`), with the run mean taken over 3 runs. Requests overlap under concurrency, so the shares below are per-request time, not wall-clock shares.

## Where one request's time goes

| Condition | Queue (ms) | Prefill (ms) | Decode (ms) | Shares queue / prefill / decode | GPU busy | Peak KV | Workflows/s |
|---|---|---|---|---|---|---|---|
| W2 P0, APC off (B04) | 0 | 396 | 1,266 | 0.00 / 0.24 / 0.76 | 99% | 0.03 | 0.200 |
| W2 P0, APC on (B05) | 0 | 350 | 1,266 | 0.00 / 0.22 / 0.78 | 99% | 0.03 | 0.205 |
| W2 P2, APC on (B06) | 0 | 186 | 1,265 | 0.00 / 0.13 / 0.87 | 98% | 0.03 | 0.228 |
| W2 P3, APC on (B06) | 0 | 174 | 1,266 | 0.00 / 0.12 / 0.88 | 98% | 0.03 | 0.230 |
| W4 P2, 16 concurrent (B07 A) | 320 | 501 | 3,311 | 0.08 / 0.12 / 0.80 | 98% | 0.43 | 1.232 |
| W4 P2 long, 16 concurrent (B07 B) | 715 | 619 | 4,823 | 0.12 / 0.10 / 0.78 | 98% | 0.76 | 0.835 |
| W4 P2 long, 24 concurrent (B07 B) | 2,649 | 1,385 | 11,983 | 0.17 / 0.09 / 0.75 | 99% | 1.00 | 0.462 |
| W4 P2 long, 32 concurrent (B07 B) | 8,702 | 1,624 | 14,418 | 0.35 / 0.07 / 0.58 | 99% | 1.00 | 0.408 |

## Three regimes

1. **One workflow at a time: decode-bound.** Decode is 76–88% of request time, at 64 output tokens per agent and 50 tokens/s. Prefix caching only attacks prefill, the remaining 12–24%. The best layout with caching (P3) cuts per-request prefill 2.3× (396 → 174 ms), yet workflow time falls only 13–16%. With realistic, longer outputs, this ceiling falls further.
2. **Concurrent, below capacity: decode compute-bound and batched.** The GPU is ≈98% busy. Throughput scales sublinearly with batching (5.4× at 16 concurrent), because each decode step slows as the batch grows: per-request decode is 1.3 s at 1 concurrent and 3.3 s at 16. Queueing appears (8%) but reuse stays intact. The bottleneck is decode FLOPs and memory bandwidth, not the KV cache.
3. **Concurrent, above capacity: KV-capacity-bound.** Once the working set exceeds the 74,592-token pool, queueing grows to 35% of request time. Prefix reuse collapses from 0.62 to 0.02, and ≈150–200 k tokens per run are prefilled again. Per-request decode also grows (4.8 → 14.4 s), because recomputed prefills are chunked into the same scheduler steps as decodes. Throughput falls 45–51% even though the GPU is still ≈99% busy. **The busy GPU does redundant work, and utilisation alone hides this.**

## What the hardware leaves

The model's weights take 14.25 GiB and the KV pool 3.98 GiB, out of 24 GiB on an RTX 3090 at `--gpu-memory-utilization 0.80` (fig 2). Another 4.29 GiB is not allocated. The pool holds 18 full 4,096-token contexts, and B07 B overflows it with 24 concurrent 3-agent workflows on ≈3.4 k-token prompts. **On this platform, KV capacity is the first resource that multi-agent concurrency exhausts.** E1 did not change the memory setting (authorization: no global serving changes, original config restored). How much more concurrency the unallocated 4.29 GiB would buy (≈80 k more tokens) is an open question for a later, separately authorised experiment.

## Ranked bottlenecks for the Platform 3 roadmap

1. KV capacity and eviction under concurrency: the 45% throughput cliff, invisible in GPU utilisation and in vLLM's recompute counter.
2. Decode time: the dominant cost in every regime below capacity; caching cannot address it.
3. Prompt layout: the original layout reuses 5–6× less than shared-first or transcript layouts (B06). It is the cheapest fix and costs no accuracy at n = 120.
4. Scheduling fairness: short workflows inherit long workflows' tail latency (B07 E).
