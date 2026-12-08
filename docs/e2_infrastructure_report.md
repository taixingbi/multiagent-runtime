# E2 — Infrastructure Qualification (E2-P0, read-only)

Recorded 2026-12-08 07:11–07:16 ET.

**Scope of the checks.**
- No server was restarted, reconfigured or reset.
- No inference request was sent. The only API calls were `GET /health`, `/v1/models`, `/version` and `/metrics`, `POST /tokenize`, and one `OPTIONS` probe of `/reset_prefix_cache` to check whether the route exists.
- Raw output: `results/e2/planning/infra_audit_raw.txt`.

**Verdict.** Both GPUs serve the same model weights with the same tokenizer and chat template, and the network between them is a clean, dedicated wired link. **They do not run the same serving stack.** gpu-node-2 runs vLLM 0.34.0 with a different block size, memory setting and API flags, and has no cache-reset endpoint. As configured today, the two replicas are not comparable enough for E2. The harmonization options in §4 need owner approval at G-E2-P0, because each one requires restarting the gpu-node-2 server.

## 1. Side-by-side configuration

| Item | gpu-node-1 (GPU 1) | gpu-node-2 (GPU 2) | Match |
|---|---|---|---|
| GPU | RTX 3090, 24,576 MiB, 350 W limit, max SM 2,130 MHz / mem 9,751 MHz | same | yes |
| PCIe (idle reading) | gen 1 ×16 (idles down; not used by E2) | gen 1 ×16 | yes |
| Driver | 595.71.05 | **595.112.07** | minor difference |
| Host | 20 threads, 31 GiB RAM, kernel 7.0.0-42 | **16 threads**, 30 GiB, kernel 7.0.0-44 | client-irrelevant |
| vLLM / torch / transformers | 0.17.1 / 2.10.0+cu128 / 4.57.6 | **0.34.0 / 2.14.0+cu130 / 5.22.2** | **no** |
| Model | `Qwen/Qwen2.5-7B-Instruct`, snapshot `a09a3545…` | same snapshot; `HF_HUB_OFFLINE=1` | yes |
| Weight files | identical blob hashes for all 4 safetensors shards | same | yes |
| `config.json`, `tokenizer.json`, `tokenizer_config.json`, `generation_config.json` | sha256 `7463bb0e…`, `c0382117…`, `5b5d4f65…`, `3a8f9087…` | identical | yes |
| Chat template + tokenization | 57 tokens for a 4-message probe (sha `79e22c1a…`); 11 tokens for a plain probe | identical token ids | **yes** |
| Precision | `--dtype float16`; checkpoint is bf16, cast at load | same (load log warns of the bf16 → fp16 cast) | yes |
| `max-model-len` | 4,096 | 4,096 | yes |
| `gpu-memory-utilization` | 0.80 | **0.85** | **no** |
| KV pool | 4,662 blocks × 16 = **74,592 tokens** (3.98 GiB), 18.21× at 4,096 | 1,168 blocks × 64 = **74,752 tokens** ("4.51 GiB available"), 18.25× | tokens within 0.2% |
| KV block size | **16** | **64** (vLLM 0.34 default, not user-set) | **no**; prefix-hit granularity differs |
| Prefix caching | on (explicit flag), sha256 hash | on (0.34 default), sha256 hash | yes |
| Chunked prefill | on, `max_num_batched_tokens = 2048` (logged) | on; not logged. 2,048 is the 0.34 OpenAI-server default for < 70 GiB GPUs (read from `arg_utils.py`) | probably yes; verify in V01 |
| `--enable-prompt-tokens-details` | **on**: per-request `cached_tokens` returned | **off**: the 0.34 code returns no `prompt_tokens_details` | **no** |
| `VLLM_SERVER_DEV_MODE` / `POST /reset_prefix_cache` | on / route exists (405 to OPTIONS) | **off / route absent (404)** | **no**: no cold-cache control |
| Execution | V1, FLASH_ATTN, CUDA graphs, TP = 1, seed 0 | V1, FLASH_ATTN, `VLLM_COMPILE` mode, TP = 1, seed 0 | engine generations differ |
| Served model name | `Qwen/Qwen2.5-7B-Instruct` | `/v1/models` id `Qwen/Qwen2.5-7B-Instruct`; metrics label is the snapshot path | API-compatible |
| Metrics | 0.17.1 set, incl. `prompt_tokens_by_source`, `prefix_cache_*`, `kv_cache_usage_perc` | superset of the same families, plus `prompt_tokens_cached_by_source`, `request_decode_time_seconds` and more | compatible for E2's counters |
| Server process | PID 171246, started 2026-12-07 07:21 ET (S-orig as restored after E1.6) | PID 3181, started 2026-12-07 20:18 ET by the owner (source repo `vllm-serving-wired` commit 11a328f, "Switch gpu-node-2 to Qwen2.5-7B-Instruct") | — |
| Current load | idle (0 running / 0 waiting, 0% util), 20,207 MiB used | idle, 2 chat requests since start (from the Mac, 10.10.10.10), 19,803 MiB used | both free |
| Clock sync | NTP active, synchronized | NTP active, synchronized | yes |

## 2. Network and routing overhead

Two paths connect the nodes. The owner's serving README documents `10.10.10.0/24` as a dedicated 1 Gbps switch for API and server-to-server traffic.

| Path | Measure | Result |
|---|---|---|
| node-1 → node-2, Wi-Fi (192.168.86.x) | ping, 20 packets | RTT avg 52.6 ms, max 210 ms. **Unusable for timing**, matching the E1 finding E-D11 |
| node-1 → node-2, wired (10.10.10.x, 1,000 Mb/s) | ping, 50 packets | RTT 0.136 / 0.389 / 0.624 ms (min / avg / max) |
| node-1 → node-2 vLLM `GET /health`, wired | 30 calls | p50 0.60 ms, p90 0.70 ms, max 1.23 ms |
| node-1 → node-1 vLLM `GET /health`, localhost | 30 calls | p50 0.56 ms, p90 1.26 ms, max 2.05 ms |
| Mac → node-1 / node-2, wired | ping 30 / `/health` 20 | RTT 0.54 / 0.59 ms avg; `/health` p50 2.5 / 1.5 ms |

**Reading.**
- From a node-1 orchestrator, a remote call to GPU 2 over the wired link costs about the same per request as a local call: about **0.05 ms** more at the HTTP level.
- An E2 payload is at most about 16 KB of prompt (4,096 tokens), or about 0.13 ms at 1 Gbps. A token stream is a few hundred bytes per step.
- Network transfer is therefore 3–4 orders of magnitude below a 20 ms decode step. Routing overhead is still measured in V01 rather than assumed (protocol §6).
- **All E2 traffic must use the wired 10.10.10.x addresses.** The Wi-Fi names `gpu-node-1` / `gpu-node-2` resolve to 192.168.86.x and must not appear in endpoint URLs.

**Orchestrator location (proposal).** Run the orchestrator on node-1, as in E1–E1.8 (E-D11):
- GPU 1 at `http://localhost:8000` or `http://10.10.10.1:8000`;
- GPU 2 at `http://10.10.10.2:8000`.

The Mac over wired is a symmetric alternative (≈1.5–2.5 ms `/health`), but it adds a third clock. V01 compares local and remote TTFT for identical warm requests and records the asymmetry.

**Cross-GPU KV transfer.** None. The two nodes are separate hosts with no NVLink and no shared PCIe root, and no KV connector is configured. Any token one replica needs that it did not compute itself is **recomputed** as prefill. E2 measures exactly that redundant prefill. KV transfer between replicas (LMCache, Mooncake-style stores, Dynamo/NIXL) is out of scope.

## 3. Consequences for the experiment

| Difference | Effect on E2 if left as is |
|---|---|
| vLLM 0.34 vs 0.17.1, different torch, compile mode and possibly default async scheduling | Per-token decode and prefill speed may differ between the GPUs. Every mixed placement would combine two different engines, so "multi-GPU vs single-GPU" would be confounded with "engine A vs engine B". B1-on-each-GPU calibrates this, but only as a covariate |
| Block size 64 vs 16 | Prefix hits are counted in whole blocks. On node-2 up to 63 trailing tokens of a shared prefix are recomputed, against up to 15 on node-1. This directly biases the redundant-prefill measurement (H5) |
| No `cached_tokens` on node-2 | No per-request cache accounting on GPU 2. Per-workflow counter deltas (`prompt_tokens_by_source`) still work in a single session, but not per request within a parallel phase |
| No `/reset_prefix_cache` on node-2 | The cold-start condition cannot be enforced on GPU 2. A per-workflow `cache_salt` (validated as an isolation mechanism in E1.7-Prefix diagnostic X) can emulate a cold cache, but it also blocks the deliberate warm conditions of block M5 |
| `gpu-memory-utilization` 0.85 vs 0.80 | KV pools are nearly equal in tokens (74,752 vs 74,592). Single-session E2 workflows use ≤ 21% of KV (E1.6 H4), so this has no practical effect |
| Driver 595.112 vs 595.71 | Not expected to matter. Recorded |

## 4. Harmonization options (decision needed at G-E2-P0)

Every option except H-0 stops the owner's gpu-node-2 server (PID 3181) for the duration of E2 and restores it afterwards. The restore uses the owner's exact launch command (`~/.bash_history` line 1136, the `gpu-node-2/README.md` §3 command) and checks `/v1/models`, the block count and the tokenizer probe. No change is made to node-1, which stays on S-orig throughout.

| Option | What changes on gpu-node-2 | Parity with node-1 | Cost / risk |
|---|---|---|---|
| **H-A (recommended): matched 0.17.1 replica** | Create a **new** conda env (e.g. `vllm0171`) with the exact node-1 versions: vllm 0.17.1, torch 2.10.0+cu128, transformers 4.57.6. Launch the S-orig command in it, with dev mode and prompt-token details. The owner's `vllm` env (0.34.0) is not modified | Full: same engine, block size 16, flags and 0.80 memory utilization. Continuity with all E1–E1.8 results | One package install (≈ 3–5 GB of wheels, ≈ 20–30 min). Driver 595.x supports cu128. The install is new software on node-2, which earlier phases avoided (E1 ran "no installs"), so it needs explicit approval |
| H-B: flags-only restart on 0.34.0 | Restart the existing env with `--block-size 16 --max-num-batched-tokens 2048 --enable-prefix-caching --enable-prompt-tokens-details --gpu-memory-utilization <tuned for ≈ 4,662 blocks>` and `VLLM_SERVER_DEV_MODE=1` | Partial: same flags and block size; the engine version still differs | No install, ≈ 5 min. The residual engine difference stays a covariate; B1-G1 vs B1-G2 then measures it |
| H-0: no change | none | none: block 64, no reset, no `cached_tokens` | Cold control via `cache_salt` only, no warm conditions (M5 dropped), redundant-prefill accounting biased by up to 63 tokens per prefix. **Not recommended** |

V01 (protocol §7) is the go/no-go check for whichever option is approved. It verifies on both GPUs:
- identical tokenization;
- `cached_tokens` agreeing with the server counters;
- the cache reset;
- prefill ms/token and decode step s(b) for b ∈ {1, 2, 4, 8, 16}.

**Pass condition:** the per-GPU s(1) differ by ≤ 3% and prefill rates by ≤ 10% (H-A), or the difference is recorded as a covariate (H-B).

## 5. Security notes (unchanged, recorded only)

- Both servers bind `0.0.0.0:8000`.
- With dev mode on, `/reset_prefix_cache` is unauthenticated. This is already the case on node-1, and H-A or H-B would add it on node-2.
- The dedicated wired subnet is not routed to the internet (owner README), but the Wi-Fi interfaces also expose port 8000.
- E2 does not change this. The owner may want node-2 restored without dev mode after E2, which is what the restore procedure does.
