# E1 Metrics Registry

Status: **qualified (B02 APC phase 13:30 ET; B02 no-cache phase 15:27 ET; pressure metrics in B07 main, 14:19–15:12 ET; closed in B09 2026-12-04).** B02 qualifies it against the live server: it confirms each metric exists, changes as expected under the microbenchmark, and fills the "Qualified" column. A metric that B02 does not confirm is not reported.

## Server metrics (vLLM 0.17.1 Prometheus `/metrics`)

"Seen" means the metric was listed on the live endpoint during the B01 audit (`results/e1/state.json`, `metrics_available`). "Unverified" means E1 code reads it if present but it was not seen; it may need a server flag E1 will not add.

| Metric | Type | Seen in B01 | E1 use | Qualified (B02) |
|---|---|---|---|---|
| `vllm:prefix_cache_queries_total` | counter (tokens queried) | yes | server-side token hit fraction = hits / queries over a run | yes (B02 APC phase; stays 0 with APC off) |
| `vllm:prefix_cache_hits_total` | counter (tokens hit) | yes | as above | yes (B02 APC phase) |
| `vllm:prompt_tokens_cached_total` | counter | yes | cross-check of the per-request `cached_tokens` sum | yes (B02 APC phase) |
| `vllm:prompt_tokens_recomputed_total` | counter | yes | recomputation (with preemption) | exists, but **not usable**: its per-run delta is 0 in every B07 run, including runs with 3–6 preemptions and ≈150–200 k lost prefix tokens, so it does not measure preemption or eviction recompute in this configuration |
| `vllm:kv_cache_usage_perc` | gauge, fraction of the KV pool in use | yes | KV utilization time series (`metrics_ts.jsonl`, 1 s) | yes (B07: 0.03 at c=1 → 1.00 at c≥24 long) |
| `vllm:num_preemptions_total` | counter | yes | preemption count per run | yes (0 below capacity; 3.7 / 5.7 mean per run at B c=24 / 32) |
| `vllm:num_requests_running` / `_waiting` | gauges | yes | queueing time series; preflight idle check | yes (waiting up to 30 at c=32) |
| `vllm:time_to_first_token_seconds` | histogram | yes | server-side TTFT mean (cross-check of client TTFT) | yes (B02 APC phase) |
| `vllm:request_prefill_time_seconds` | histogram | yes | mean prefill time per run | yes (B02 APC phase) |
| `vllm:request_prefill_kv_computed_tokens` | histogram | yes | tokens actually prefilled (uncached) | yes (B02 APC phase) |
| `vllm:request_prompt_tokens` | histogram | yes | prompt length distribution | yes (count tracks requests) |
| `vllm:cache_config_info` | info gauge | yes | block size, number of GPU blocks, prefix-caching mode (run meta, preflight) | yes (B02 APC phase) |
| `vllm:request_decode_time_seconds` | histogram | unverified | mean decode time per run | yes (B02 APC phase) |
| `vllm:request_queue_time_seconds` | histogram | unverified | mean server queue time per run | yes (B02 APC phase) |
| `vllm:e2e_request_latency_seconds` | histogram | unverified | server-side end-to-end latency | yes (B02 APC phase) |
| `vllm:kv_block_lifetime_seconds`, `vllm:kv_block_idle_before_evict_seconds`, `vllm:kv_block_reuse_gap_seconds` | histograms | unverified | direct retention and eviction evidence for B08, if present | **absent** → B08 eviction is inferred |

There is no per-block ownership or per-eviction event stream. B08 labels eviction and retention as **inferred**, from controlled probes and hit changes, unless the `kv_block_*` histograms qualify.

## Per-request fields (client and server usage, `request_ledger.jsonl`)

| Field | Definition |
|---|---|
| `input_tokens` | `usage.prompt_tokens`: templated prompt length |
| `cached_tokens` | `usage.prompt_tokens_details.cached_tokens`: prompt tokens served from the prefix cache. Needs `--enable-prompt-tokens-details`, which is on. |
| `output_tokens` | `usage.completion_tokens` |
| `ttft_ms` | client wall time from sending the request to the first streamed chunk with content. Includes network, queueing and prefill. |
| `e2e_ms` | client wall time from sending the request to the end of the stream |
| `status` | `ok` or `error`. A timeout is an error whose message contains `Timeout`. Failed requests are never retried silently. |

## Derived metrics (`scripts/aggregate.py`, one row per run)

| Metric | Definition | Note |
|---|---|---|
| token-level cached fraction | Σ `cached_tokens` / Σ `input_tokens` over successful requests | the primary reuse measure |
| request-level hit rate | share of successful requests with `cached_tokens` > 0 | distinct from token reuse: one 16-token block counts as a hit |
| reuse bound (`analyze_prefix.py`) | ⌊min(LCP, n−1)/16⌋·16 against the best earlier prompt, at the token level | the most APC could serve |
| workflow latency | max `t_end` − min `t_start` over a workflow's requests | includes intentional dependency delay (`gap_s`), which is reported separately |
| request / workflow throughput | successful requests (workflows) ÷ run wall time | wall time excludes warm-up |
| server queue / prefill / decode | histogram Δsum / Δcount over the run | run means only; no per-request breakdown |
| KV usage mean / max | over 1 s samples of `vllm:kv_cache_usage_perc` | allocated blocks, including cached-but-free blocks? → B02 determines this |
| GPU utilization, memory, temperature | `nvidia-smi` sampled every 500 ms on node-1 | utilization is the SM-activity sample, not FLOP efficiency |
| accuracy | final answer (MAFB rule) correct; math numeric exact match, QA normalized exact match (F1 also kept) | real tasks only, never synthetic |
| JSON-only rate / role-adherence rate | share of workflows where every role's output is exactly one JSON object / satisfies its role checks | semantic validation for B06 |
| verifier effect | kept_correct / fixed / broke / kept_wrong / rejected_correct / rejected_wrong | "broke" is a harmful change to a correct answer |

## Statistical units (`src/e1/stats.py`)

- **Performance.** One value per independent run (3 repetitions). CIs come from a percentile bootstrap over runs. Request-level spread is never reported as uncertainty.
- **Correctness.** Task-paired comparisons: exact McNemar test plus a paired bootstrap CI of the accuracy difference.
