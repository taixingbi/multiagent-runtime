# E1 — Environment Audit (B01)

Recorded 2026-12-04 10:36 ET. The audit was read-only: no restart, no cache reset, and no configuration change. Machine-readable copy: `results/e1/state.json`.

## Hardware and software (gpu-node-1)

| Item | Value | Source |
|---|---|---|
| GPU | NVIDIA GeForce RTX 3090, 24,576 MiB, 350 W power limit | `nvidia-smi` |
| Driver / CUDA | 595.71.05 / 13.2 | `nvidia-smi` |
| Host | 20 CPU threads, 31 GiB RAM, kernel 7.0.0-42-generic | `nproc`, `free`, `uname` |
| vLLM / torch / transformers | 0.17.1 / 2.10.0+cu128 / 4.57.6 (conda env `vllm`) | package versions |
| Model | `Qwen/Qwen2.5-7B-Instruct`, HF snapshot `a09a35458c702b33eeacc393d103063234e8bc28` | HF cache |
| Tokenizer revision | same snapshot (`tokenizer_revision=None` → model revision) | engine config log |
| Architecture | Qwen2: 28 layers, 28 query heads, 4 KV heads (GQA), hidden 3584, head_dim 128 | `config.json` |
| Weight precision | float16, no quantization (`quantization=None`) | engine config log |
| KV cache precision | `kv_cache_dtype=auto` → float16 | `cache_config_info` |
| `gpu_memory_utilization` | 0.80 | launch args |
| `max_model_len` | 4,096 | launch args |
| `max_num_seqs` | 256 (vLLM 0.17.1 default for OPENAI_API_SERVER on this GPU class; consistent with the logged default `max_num_batched_tokens=2048`). Not set explicitly. | `arg_utils.py` defaults |
| Block size | 16 tokens | `cache_config_info` |
| GPU KV blocks | 4,662 → 74,592 tokens; 18.21× max concurrency at 4,096 tokens | log + metrics |
| Prefix caching | enabled; hash `sha256`; `kv_offloading_backend=native`, no CPU offload (`cpu_offload_gb=0`, `num_cpu_blocks=None`); `swap_space=4 GiB` | `cache_config_info` |
| Chunked prefill | enabled, `max_num_batched_tokens=2048` | log |
| Execution | V1 engine, CUDA graphs (PIECEWISE), `enforce_eager=False`, TP=1, `seed=0` | log |
| Model weight memory | 14.25 GiB | log ("Model loading took") |
| KV pool reported by vLLM | 3.98 GiB ("Available KV cache memory") | log |

### KV accounting check

The theoretical value is 2 × 28 layers × 4 KV heads × 128 head_dim × 2 B = **57,344 B per token** (56 KiB), or 917,504 B per 16-token block. Multiplied out, 4,662 blocks × 16 tokens × 57,344 B = 4,277,403,648 B = **3.98 GiB**. This matches the engine's reported pool exactly, so the reported pool contains no block-rounding residue. B02 will measure workspace and activations, and the gap between `nvidia-smi` and weights + KV.

## Original serving configuration (to restore after E1)

The server process is PID 455271, re-parented to PID 1 and launched with nohup. It is **not** a systemd unit. It has been up since 2026-11-21 08:44 node time. Its environment sets `CUDA_VISIBLE_DEVICES=0` and `VLLM_SERVER_DEV_MODE=1`; only these keys were read. The launch command was:

```
vllm serve Qwen/Qwen2.5-7B-Instruct --host 0.0.0.0 --port 8000 --dtype float16 \
  --max-model-len 4096 --gpu-memory-utilization 0.80 --enable-prefix-caching --enable-prompt-tokens-details
```

The service logs to `~/vllm.log` (163 MB, active). `VLLM_SERVER_DEV_MODE=1` enables `POST /reset_prefix_cache`. The log shows earlier resets from 2026-11-21, made during prior per-tenant cache tests.

**Security note.** The dev-mode reset endpoint is unauthenticated and the server binds to `0.0.0.0`. The existing serving guide already warns about this. E1 does not change it, and it is recorded here only as part of the original configuration to restore.

## Metrics available (`/metrics`, vLLM 0.17.1)

The prefix-cache, KV and scheduling families below are present. B02 qualifies each one.

- `vllm:prefix_cache_queries_total`, `vllm:prefix_cache_hits_total` (token-level counters)
- `vllm:prompt_tokens_total`, `vllm:prompt_tokens_cached_total`, `vllm:prompt_tokens_recomputed_total`, `vllm:prompt_tokens_by_source_total`
- `vllm:request_prefill_kv_computed_tokens` (histogram), `vllm:request_prompt_tokens`
- `vllm:kv_cache_usage_perc`
- `vllm:num_requests_running`, `vllm:num_requests_waiting`, `vllm:num_preemptions_total`
- `vllm:time_to_first_token_seconds`, `vllm:request_prefill_time_seconds`
- `vllm:external_prefix_cache_*` (connector, unused here), `vllm:mm_cache_*` (multimodal, unused)
- `vllm:cache_config_info`

Per-request reuse is available via `usage.prompt_tokens_details.cached_tokens`, because the server was launched with `--enable-prompt-tokens-details`.

**Not exposed:** block-level eviction events and block ownership. B02 and B08 will use explicitly labelled indirect measurements for these.

## Existing workloads and occupancy

At audit time the GPU was at 100% utilization with 20,207 MiB used. The load was another project's experiment (MultiAgentFailBench P16.1, Qwen-7B injection runs). For E1 that is a temporary resource-occupancy constraint only, with no scientific or experimental dependency (E-D09). Per the E1 authorization ("Do not interrupt unrelated experiments"; restarts only "when the node is not serving unrelated workloads"), E1 defers all node-1 GPU work until P16.1 releases the node: B02, B04–B07, any restart, and any `/reset_prefix_cache`. Node-1 also runs desktop processes (`gnome-terminal`, `update-manager`) that do not use the GPU.

## Existing infrastructure reviewed (`vllm-serving-wired`, read-only)

- `gpu-node-1/README.md` — serve command, metrics, reset endpoint, `nvidia-smi dmon`.
- `per_tenant_cache/PER_TENANT_PREFIX_CACHE_GUIDE.md` — the same launch command. It documents a prior two-tenant smoke test showing a 1,072 / 1,080 cached-token hit on repeats (99.3%) and a 16-token cross-tenant hit, which is one block of the chat-template prefix. This is evidence that cache reuse works in this deployment; B02 re-verifies it.
- `test_per_tenant_cache_retry.py` — a standard-library client that reads `cached_tokens`. E1 reuses its approach rather than building new infrastructure.
- `scripts/gpuwatch.sh` — a GPU sampler.

gpu-node-2 is out of scope for E1 and was not touched.
