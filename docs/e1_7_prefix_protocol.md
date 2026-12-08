# E1.7-Prefix Protocol: Topology-Aware Shared-Prefix Scheduling Pilot

Platform 3, `multiagent-runtime`. Written and frozen 2026-12-07, before any pilot GPU data (commit recorded in `e1_7_prefix_pilot_report.md`).

This pilot was authorized by the owner on 2026-12-07 with a budget of ≤ 2 GPU-h. It is an exploratory pilot, not a confirmatory experiment. It changes nothing in E1–E1.6.

## 1. Question

In a Planner → k parallel Executors → Verifier workflow, do the Executors redundantly prefill their shared prompt prefix when it is not yet cached? And can explicit shared-prefix scheduling beat vLLM's default automatic prefix caching (APC) **end to end**, including all warm-up and orchestration overhead?

**RQ-P1.** Do simultaneously submitted Executors perform redundant prefill on a cold shared prefix?

**RQ-P2.** Does explicit shared-prefix precomputation reduce that redundancy?

**RQ-P3.** Does the saved computation outweigh the added scheduling and warm-up latency?

**RQ-P4.** Under which conditions (prefix length L, fan-out k) does proactive scheduling win?

## 2. Prior evidence and pre-registered expectation

All three sources below were read before the pilot.

**Installed vLLM 0.17.1 source** (gpu-node-1, read-only; tier **I** for what it implies about runtime behavior):
- `v1/core/kv_cache_manager.py::allocate_slots` calls `coordinator.cache_blocks(request, num_tokens_to_cache)` when blocks are **allocated** (scheduled), before the forward pass runs.
- `v1/core/sched/scheduler.py` (waiting-queue loop) calls `kv_cache_manager.get_computed_blocks(request)` for each newly scheduled request, and has no guard against blocks that are still being computed.
- So a later request in the same scheduling step should hit an earlier request's just-allocated prefix blocks and compute only its own suffix.

**vLLM design doc** (`docs.vllm.ai/en/latest/design/prefix_caching.html`, read verbatim): "If an allocated block is already full of tokens, we immediately add it to the cache block, so that the block can be reused by other requests in the same batch."

**Existing E1.6 data** (measured, B04 T2k4, P0 layout, where the Executor prefix is cold):
- Branch 0 reported 0 cached tokens.
- Branches 1–3, submitted 0.4–8 ms later, reported 1,472 of 1,502 cached tokens.

**Pre-registered expectation:**
- Strategy A already avoids nearly all redundant prefill.
- B and C add latency: B waits one TTFT before releasing the other branches; C adds tokenization plus a warm-up prefill on the critical path.
- D can win only by excluding work, and is a diagnostic only.
- X (cache salted per branch) should show the redundancy that vLLM avoids.

The expected outcome is **NO-GO**. The pilot is run to measure this, not to assume it.

## 3. Setup

| Item | Value |
|---|---|
| Server | S-orig, unchanged: vLLM 0.17.1, Qwen2.5-7B-Instruct fp16, APC on, max-model-len 4,096, chunked prefill, gpu-memory-utilization 0.80, `VLLM_SERVER_DEV_MODE=1` (prefix-cache reset). No restart |
| Client | Node-local (localhost), one session, one workflow at a time |
| Cache state | `POST /reset_prefix_cache` before **every** execution, then a 0.3 s idle gap |
| Prompts | Synthetic. Role-specific system lines, so the Planner's prompt shares no prefix with the Executors and the Executor prefix is cold |
| Executor prompt | `[system: Executor] SHARED CONTEXT: <document> PLAN: <planner output> YOUR SUBTASK (i of k): <40 unique words>` |
| Shared prefix L | The token-level longest common prefix of the k Executor prompts (server tokenizer, chat template). The document length is calibrated per cell (binary search over word count, `/tokenize` only, untimed) so that L ≈ 256, 1,024 or 2,048 tokens |
| Unique suffix | 40 seeded words, about 90 tokens, fixed per (rep, branch) |
| Outputs (fixed length, `ignore_eos`) | Planner 32; Executors 256 in total, split 256/k each (matched across k); Verifier 16 |
| Fan-out k | 2, 4, 8 |
| Repetitions | 10 per (k, L) cell; each rep has a fresh document seed |
| Order | Cells shuffled within each rep; strategy order shuffled within each cell (seeded, `--seed 1701`) |
| Identity check | All strategies of a cell must use identical Executor messages (`exec_msgs_sha`) |
| Context | Largest prompt ≈ 2,048 + 120 tokens, well below 4,096 |

## 4. Strategies

| Code | Role | What changes |
|---|---|---|
| **A** | baseline | All k Executors submitted at once (vLLM default) |
| **B** | candidate | Executor 0 submitted alone. The other k − 1 are submitted the moment its first output token streams back (its prefill is then complete and its blocks are cached). It does not wait for decode |
| **C** | candidate | After the Planner: `/tokenize` the k prompts (concurrently), take their exact common token prefix rounded down to a 16-token block, prefill that with one `/v1/completions` request (token ids, 1 output token), then submit all k at once. **Tokenize + warm-up time is inside the measured end-to-end time** |
| **D** | diagnostic only | As C, but tokenize + warm-up are excluded from the timed segments. Upper bound; never the fair comparison |
| **X** | diagnostic only | As A, but every Executor carries its own `cache_salt` (supported in 0.17.1 chat completions), so no Executor can reuse another's prefix. This is the counterfactual "no sharing" redundancy |

Cache availability is confirmed:
- in B, by the first streamed token of Executor 0 (its prefill has finished);
- in C, by the warm-up request's completion;
- in every strategy, **afterwards**, by each Executor's server-reported `prompt_tokens_details.cached_tokens` and by `/metrics` deltas.

## 5. Measurements

Per execution, recorded in `executions.jsonl` and `request_ledger.jsonl`:

| Metric | How it is measured |
|---|---|
| End-to-end latency (e2e) | Sum of timed segments (all segments for A, B, C, X; D excludes warm-up). **Primary** |
| Executor phase | Executor start to last Executor end; for C this includes tokenize + warm-up |
| Executor prefill phase | Executor phase start to the last Executor's first token |
| Per-Executor TTFT | Client ledger |
| Cached / uncached input tokens and prefix hit rate | Per request, server-reported `cached_tokens` |
| Redundant prefill tokens | (Σ Executor uncached tokens + warm-up uncached tokens) − (L_aligned + Σ(prompt_i − L_aligned)). L_aligned is the cell's common prefix rounded down to 16 |
| Server telemetry (deltas per execution) | `prompt_tokens_by_source[local_compute / local_cache_hit]`, `prefix_cache_hits/queries`, `iteration_tokens_total_sum/count`, `request_prefill_time_seconds_sum`, `request_prefill_kv_computed_tokens_sum`, preemptions |
| Decode throughput | Executor output tokens / Executor request span |
| KV-cache usage | `/metrics` gauge, polled every 0.25 s; peak over the execution |
| GPU energy | nvidia-smi `power.draw` at 100 ms, integrated over the execution |
| Warm-up overhead | C's tokenize + warm-up time; B's gate wait |
| Orchestration overhead | Time between Planner end and first Executor start, plus between last Executor end and Verifier start |

A higher cache hit rate is **not** treated as a performance gain. Only e2e latency and energy decide.

## 6. Prerequisite gate (validation run V01, before the pilot)

V01: k = 4, L = 1,024, 2 reps, all 5 strategies (10 executions). The pilot proceeds only if **all** of these hold:

| Check | Criterion |
|---|---|
| V-err | 0 failed requests |
| V-ident | All strategies in a cell have the same `exec_msgs_sha` |
| V-warm | In C and D, every Executor's `cached_tokens` ≥ L_aligned − 16 |
| V-salt | In X, every Executor's `cached_tokens` = 0 |
| V-recon | Per execution, server `local_cache_hit` delta = Σ client `cached_tokens` (all requests including warm-up), within 2% |
| V-len | L measured within ±16 tokens of target (±48 for 2,048) |
| S-orig | Server args match S-orig; one GPU compute process (vLLM); 0 running and 0 waiting requests before start |

If V-warm, V-salt or V-recon fails, cache availability cannot be established or measured reliably. **The pilot stops and is reported as such.**

## 7. Frozen decision criteria (pilot gate)

- **Unit:** the rep. Each cell has 10 paired reps (same prompts, all strategies).
- **Contrast:** strategy S vs A, on the per-rep relative difference Δ = (S − A) / A of e2e latency and of energy.
- **Test:** exact two-sided sign test per cell. Holm correction over the 18 primary contrasts (B and C × 9 cells).

| Outcome | Rule |
|---|---|
| **GO** | For B or C in at least one cell: median Δe2e ≤ −5%, Holm-adjusted p < 0.05, and median Δenergy ≤ +2% |
| **NO-GO** (close as a negative result) | No B or C contrast meets GO |
| Mechanism reading (descriptive; it does not change the verdict) | "vLLM already deduplicates" if A's median redundant prefill ≤ 5% of (k − 1) × L_aligned in every cell, while X's is ≥ 50% |

- **If GO:** propose (not build) an adaptive rule over L, k, cache state, prefill and decode cost, and warm-up overhead.
- **If NO-GO:** report the cost of B and C relative to A, D's bound, and X's counterfactual, and close the direction.

## 8. Budget and stopping

| Run | Executions | Expected GPU time |
|---|---|---|
| V01 | 10 | about 2 min |
| P01 | 10 reps × 9 cells × 5 strategies = 450 | about 30–45 min |

- **Hard cap:** 2 GPU-h measured as runner wall time on the GPU node (calibration `/tokenize` included).
- If P01 exceeds 75 min, it is stopped after the current rep and analysed as is.
- Any failed request stops the run (exit 2), and it is reported.

## 9. Integrity rules

- Pilot data is not pooled with any E1–E1.6 data.
- Every execution is kept; there is no outlier removal.
- Negative results are reported.
- Measured quantities (timings, counters, cached tokens) are kept separate from inferences about vLLM internals (tier I).
- No vLLM source, flag or server change.
- No multi-session, multi-GPU, AWS or Bedrock.
- Existing uncommitted `.gitignore` edits and raw traces are left untouched; only this pilot's own files are committed.
