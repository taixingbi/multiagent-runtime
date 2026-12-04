# E1 B02 — GPU Memory and KV Cache Qualification

Status: **complete (B09 2026-12-04). APC phase measured on gpu-node-1 against localhost (2026-12-04 13:30–13:32 ET; E-D11).** An earlier measurement over the Mac–node Wi-Fi link (13:16–13:18 ET) was invalidated for network jitter and archived. The no-cache phase ran after the controlled restart (15:27–15:28 ET) and is below. Raw data: `results/e1/raw/B02_micro_apc/` and `results/e1/b02_memory_raw.txt`.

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
| 256 | 77 [76–137] | 26 [26–26] | 68 [67–68] | 240 / 16 |
| 512 | 153 [152–154] | 27 [26–27] | 155 [153–155] | 496 / 16 |
| 1,024 | 232 [230–234] | 29 [29–29] | 230 [226–231] | 1,008 / 16 |
| 2,048 | 430 [427–434] | 33 [32–34] | 425 [423–428] | 2,032 / 16 |
| 3,072 | 665 [657–671] | 36 [36–36] | 655 [648–656] | 3,056 / 16 |

Observations:

1. **Reuse occurs, at full-block granularity.** A warm identical prompt reuses n − 16 tokens: every full block except the last, which vLLM always recomputes so it can produce logits. A nonmatching prompt of the same shape reuses exactly 16 tokens, one block covering the shared system prompt and chat-template opener.
2. **Warm TTFT is almost flat (26 → 36 ms over 256 → 3,072 tokens).** Cold TTFT grows almost linearly, at about 0.21 ms per token. At 3,072 tokens the warm TTFT is 18× lower.
3. Cold (right after `/reset_prefix_cache`) and nonmatching prompts have the same TTFT within noise. The reset adds no measurable first-request cost; an apparent 50–90 ms cost in the invalidated Wi-Fi run was a network artifact.
4. Single-stream decode is 50.0 tokens/s (median) and does not depend on caching.

Server counters over the APC phase: 138,215 prompt tokens, of which 34,560 were cache hits (25.0%). That equals the client-side `cached_tokens` sum and the `prompt_tokens_by_source{local_cache_hit}` counter. There were 0 preemptions, and queue time was negligible (2 ms total across 100 requests).

## Metrics qualification (APC phase)

See `docs/e1_metrics_registry.md`. Confirmed to exist and to move consistently: prefix-cache queries and hits, `prompt_tokens_cached_total`, `prompt_tokens_by_source_total{local_cache_hit,local_compute}`, and the prefill, decode, queue, end-to-end, TTFT and `prefill_kv_computed_tokens` histograms. **Absent:** the `kv_block_lifetime`, `kv_block_idle_before_evict` and `kv_block_reuse_gap` histograms. This server configuration does not expose them (the enabling option was not identified, and E1 does not change serving flags). Eviction and retention in B08 are therefore **inferred**.

## No-cache phase (APC off, restarted server, 15:27–15:28 ET)

Same prompts and lengths, five repetitions, then a repeat of each prompt (`noapc_repeat`), which reuses 0 tokens when APC is off. TTFT median, with min–max for the first pass; cold APC TTFT is from the table above.

| Input tokens | APC off | APC off, same prompt repeated | Cached tokens (both) | APC on, cold |
|---|---|---|---|---|
| 256 | 65 [64–71] | 68 | 0 | 77 |
| 512 | 141 [140–142] | 145 | 0 | 153 |
| 1,024 | 216 [214–217] | 228 | 0 | 232 |
| 2,048 | 411 [406–417] | 418 | 0 | 430 |
| 3,072 | 640 [632–644] | 643 | 0 | 665 |

1. **With APC off, nothing is reused.** Across all 50 requests the server counters show `prefix_cache_queries_total` = `hits` = `prompt_tokens_cached_total` = 0, and 69,110 tokens were computed locally. This is the clean baseline for B04 and the B06 no-cache arms.
2. **APC bookkeeping costs 3–7% TTFT on a cold miss** (for example 640 vs 665 ms at 3,072 tokens). That is small, consistent across lengths, and measured on one server per mode. Two restarts separate the measurements, so part of it can be run-to-run drift. It is far smaller than the 18× warm-hit gain.
3. Decode is 50 tokens/s with APC on or off.

Figure 2 (`results/e1/figures/fig02_gpu_memory.png`) draws the memory table above.
