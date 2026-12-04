# E1 B02 — GPU Memory and KV Cache Qualification

Status: **APC phase being re-measured from gpu-node-1 (E-D11).** The first APC measurement (13:16–13:18 ET) was taken over the Mac–node Wi-Fi link. Its latencies are network-contaminated, and the tables below are replaced when the node-local rerun completes. The memory accounting and the cached-token counts are unaffected. The no-cache phase (`B02_noapc`) runs after the controlled restart and is appended here. Raw data: `results/e1/raw/B02_micro_apc/` and `results/e1/b02_memory_raw.txt`.

## GPU memory accounting (gpu-node-1, RTX 3090, 24,576 MiB)

| Component | Size | Source |
|---|---|---|
| Model weights (Qwen2.5-7B-Instruct, fp16) | 14.25 GiB | vLLM log, "Model loading took 14.25 GiB" |
| KV cache pool (preallocated) | 3.98 GiB = 74,592 tokens = 4,662 blocks of 16 | vLLM log; matches theory exactly (below) |
| Activations, workspace, CUDA graphs, CUDA context | ≈1.48 GiB | remainder: process total − weights − pool |
| vLLM engine process total | 20,184 MiB (19.71 GiB) | `nvidia-smi --query-compute-apps` |
| Whole GPU, as nvidia-smi reports it | 20,207 MiB, both idle and under load | `nvidia-smi` |

`--gpu-memory-utilization 0.80` gives a budget of 19.2 GiB. The process actually holds 19.71 GiB, about 0.5 GiB more, which is consistent with CUDA context and graph memory that vLLM's profiler does not count. nvidia-smi memory is constant because the pool is preallocated, so **nvidia-smi cannot measure cache occupancy**. E1 uses `vllm:kv_cache_usage_perc` for that.

## Theoretical KV size

KV bytes per token = 2 (K and V) × 28 layers × 4 KV heads (GQA) × 128 head dim × 2 bytes (fp16) = **57,344 B ≈ 56 KiB**.

74,592 tokens × 57,344 B = 4.2774 GB = **3.98 GiB**, the same as the allocated pool. The pool holds 18.2 full 4,096-token contexts, and block rounding is 16 tokens.

## Prefix-cache behavior (microbenchmark, APC on)

Five repetitions per length. Prompts were calibrated to exact templated token counts with `/tokenize`; output was fixed at 32 tokens. TTFT is measured at the client, in ms; the table shows the median with min–max in brackets.

| Input tokens | Cold (cache reset) | Warm (same prompt) | Nonmatching (other prompt cached) | Cached tokens: warm / nonmatch |
|---|---|---|---|---|
| 256 | 142.7 [106–176] | 38.9 [36–44] | 85.8 [79–94] | 240 / 16 |
| 512 | 256.7 [184–262] | 39.2 [38–43] | 166.7 [161–173] | 496 / 16 |
| 1,024 | 375.5 [299–462] | 41.6 [38–70] | 243.8 [232–285] | 1,008 / 16 |
| 2,048 | 538.2 [463–624] | 48.4 [42–57] | 433.9 [427–490] | 2,032 / 16 |
| 3,072 | 758.8 [673–830] | 53.8 [45–60] | 681.3 [661–712] | 3,056 / 16 |

Observations:

1. **Reuse occurs, at full-block granularity.** A warm identical prompt reuses n − 16 tokens: every full block except the last, which vLLM always recomputes so it can produce logits. A nonmatching prompt of the same shape reuses exactly 16 tokens, one block covering the shared system prompt and chat-template opener.
2. **Warm TTFT is almost flat (39 → 54 ms over 256 → 3,072 tokens).** Cold TTFT grows roughly linearly. At 3,072 tokens the warm TTFT is 14× lower.
3. **"Cold" right after `/reset_prefix_cache` is slower than "nonmatch" even at 256 tokens (143 ms vs 86 ms), though both compute nearly all tokens.** The first request after a reset appears to pay a fixed cost of roughly 50–90 ms. B05 therefore separates cold-run effects from steady state and does not read the cold-minus-warm difference as pure prefill time.
4. Single-stream decode is about 50 tokens/s (median 50–58) and does not depend on caching.

Server counters over the APC phase: 138,215 prompt tokens, of which 34,560 were cache hits (25.0%). That equals the client-side `cached_tokens` sum and the `prompt_tokens_by_source{local_cache_hit}` counter. There were 0 preemptions, and queue time was negligible (2 ms total across 100 requests).

## Metrics qualification (APC phase)

See `docs/e1_metrics_registry.md`. Confirmed to exist and to move consistently: prefix-cache queries and hits, `prompt_tokens_cached_total`, `prompt_tokens_by_source_total{local_cache_hit,local_compute}`, and the prefill, decode, queue, end-to-end, TTFT and `prefill_kv_computed_tokens` histograms. **Absent:** the `kv_block_lifetime`, `kv_block_idle_before_evict` and `kv_block_reuse_gap` histograms. This server configuration does not expose them (the enabling option was not identified, and E1 does not change serving flags). Eviction and retention in B08 are therefore **inferred**.

## Pending

- The no-cache phase: same lengths, plus a repeat that must show 0 cached tokens with APC off.
- Figure 2 (memory allocation) is generated from the table above in B09.
