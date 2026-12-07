# E1.6 Experimental Protocol

Status: **approved by the owner 2026-12-07 (full core matrix, no trims; B05 conditional; T4 exploratory pilot), amended before any data by T16-D08–D11.** The work points marked "pilot-gated" are fixed at G-E1.6-P1 by the rules below, before any B01 data exists.

## 1. Setup

- **Serving:** S-orig, restored and preflighted 2026-12-07 07:31 ET. Qwen2.5-7B-Instruct, vLLM 0.17.1, fp16, max-model-len 4,096, APC on, gpu-memory-utilization 0.80, 4,662 KV blocks (74,592 tokens). No restart is planned.
- **Client:** runs on gpu-node-1 itself (node-local, as in E1.5 and E1.5s), so there is no network hop in the timings. Code is synced to `~/e16topo_runner/`.
- **Session:** one workflow at a time. Branches within a workflow run concurrently. Before each workflow the prefix cache is reset and the client idles 1 s, so every workflow starts cold and alone.
- **Ownership:** the GPU must be idle and free of external occupants (`configs/gpu_external_occupancy.json`), checked by preflight. Stop if ownership is uncertain.

## 2. Two regimes

| Regime | Tasks | Outputs | Purpose |
|---|---|---|---|
| **Matched work** (B01–B04) | synthetic documents: 8 per task, deterministic per seed, identical across topologies within a seed | fixed length (`ignore_eos`); workflow totals (P, E, V) identical across topologies; no JSON schema | isolate structure from work. Performance only; never scored for quality |
| **Natural workflow** (B05, conditional) | 120 real tasks (60 GSM8K, 60 HotpotQA; E1 manifest) | natural length, MAFB max_tokens 768, JSON schema | realistic token use and quality |

**Matching rule.** Within a comparison, topologies have the same documents, the same task text and the same total generated tokens. Calls, critical-path depth and input tokens are **not** matched, because they define the topology. They are reported per workflow (`topology_design.md`). A latency difference is attributed to topology only when the total-output and document matching holds. Where input tokens also differ by more than 10%, the prefill share is reported alongside, so readers can judge the effect of input volume.

**Unavoidable differences, documented:**
- T2 sends the shared context k times; it is prefix-cached when shared.
- T3 re-reads its growing history every round.
- T2's verifier sees k candidate blocks of the same total length, so formatting overhead grows with k.
- The revision note in T3 is one extra line per round.

## 3. Work points

| Point | Docs | (P, E, V) workflow totals | Role |
|---|---|---|---|
| **D-heavy** | 800 words (T16-D11) | (128, 1024, 64) | B01, B02, B04: executor decode ≈ 84% of output |
| **D-light** | 800 words | (128, 256, 64) | B02: executor ≈ 57% of output |
| **Loop** | 600 words | per round (128 planner, E 256, V 64), unmatched | B03 |

**Pilot-gated rules for G-E1.6-P1:**
1. If T1 wall at D-heavy exceeds 40 s, E drops to 768.
2. If any B03 request would exceed 4,096 tokens (preflight length check over the exact prompts), E per round drops to 192.
3. If the pilot shows T2k8 failing (errors, or peak KV > 50%), k = 8 is dropped and reported.

## 4. Blocks and matrix

Seeds: pilot 900–901; main 911–913, three runs per condition. One run = 20 workflows over 20 tasks per seed, and the same tasks for every topology at that seed.

| Block | Question | Conditions (topology label, layout P3 unless noted) | Runs |
|---|---|---|---|
| **B00** validation + pilot | instrumentation, sizing, quality protocol | see §6 | 19 short |
| **X01** T4 hybrid pilot (exploratory) | does parallel + verify/revise behave as a composition of T2 and T3? | D-heavy, seed 902, 10 workflows: T1, T2k4, T3n2, T4k2n2, T4k4n2, T4k2n2 under P0 | 6 short |
| **B01** matched comparison | RQ1, RQ4 | D-heavy: T1, T2k2, T2k4, T3n2, T3n3 | 5 × 3 = 15 |
| **B02** fan-out scaling | RQ1, RQ2 | D-heavy: T2k8 (k = 1, 2, 4 come from B01); D-light: T1, T2k2, T2k4, T2k8 | 5 × 3 = 15 |
| **B03** loop scaling | RQ3 | Loop point, unmatched: n ∈ {1, 2, 3} × layout {P0, P3} | 6 × 3 = 18 |
| **B04** context sharing | RQ5, RQ3 | D-heavy: T2k4 partition (P3), T2k4 shared P0, T2k4 shared P2, T3n2 P0, T3n2 P2 (P3 shared comes from B01) | 5 × 3 = 15 |
| **B05** natural (conditional) | RQ1–RQ5 under realistic use; quality | 120 real tasks: T1, T2k4 redundant (executors T = 0.7, seeds 1–4), T3n2; one run each at seed 911 | 3 long |
| T4 hybrid | — | **exploratory only** (X01; owner 2026-12-07). Never pooled with, or added to, the confirmatory matrix | — |

Total: core 63 runs (B01–B04), pilot 19 runs (B00) + 6 exploratory (X01), conditional 3 (B05).

**Order.** Within a block, conditions are interleaved per seed (seed-major, condition order rotated by seed), so drift does not line up with a condition.

## 5. Hypotheses and decision rules (pre-registered)

The unit is the **run**, n = 3. Paired by seed: the same tasks across topologies. Primary statistic: the ratio of median workflow wall time to T1's at the same point, per seed; summary = mean of 3 seeds. Intervals: paired bootstrap over seeds (coarse, 10 resamples) and t (df = 2). The per-task paired ratio over 60 tasks is reported as a secondary, within-run view. Holm correction across each hypothesis family's primary contrasts.

| H | Primary contrast | Supported if | Not supported if |
|---|---|---|---|
| H1 | T2k4 / T1 wall, D-heavy (B01) | ≤ 0.60, with the upper CI < 0.80 | ≥ 0.80 |
| H2 | (a) ratio(T2k4, D-light) − ratio(T2k4, D-heavy); (b) [r(k4) − r(k8)] / [r(k2) − r(k4)], D-heavy | (a) ≥ 0.15 and (b) < 0.5 | (a) < 0.05, or (b) ≥ 1 |
| H3 | T3n2 / T1 and T3n3 / T1, D-heavy (B01) | both ≥ 1.05, CI excluding 1, and T3n3 > T3n2 | either ≤ 1.0 |
| H4 | peak KV usage, all B01–B04 conditions; effective decode batch vs wall | every peak < 0.50 | any peak ≥ 0.50 (reported as a finding) |
| H5 | cached fraction of T3 requests, P3 − P0, at n = 2 and 3 (B03) | ≥ 0.20, CI excluding 0 | < 0.05 |
| H6 | T2k4 partition / shared and P0 / P3 wall, D-heavy (B04) | |ratio − 1| < 0.10 for both, with the CI inside ±0.15 | either ratio's CI excludes ±0.10 (a context effect; reported) |

Quality (B05) is descriptive: accuracy per topology, McNemar against T1, and verifier effect (E1 categories). With n = 120, differences below about 10 points are not detectable (E1 power note). No quality claim is primary.

## 5a. Separating topology from computational demand (T16-D09)

"Matched work" in B01–B04 means **matched output tokens and identical documents**. It is not fully matched computation:
- calls, input tokens and prefill differ by topology;
- cached tokens differ by topology and layout.

Every comparison therefore reports, per topology:
- input, uncached-prefill, cached and output tokens;
- calls;
- depth;
- critical path;
- orchestration time.

It also applies a frozen **per-request cost model**, fitted in B00 on pilot requests that ran alone: e2e = a + b · uncached prefill + c · output.

- **serial_equiv** = Σ over a workflow's requests of the model cost: the time its computational demand would take executed one call at a time.
- **demand ratio** = serial_equiv(topology) / serial_equiv(T1): the effect of *how much work* the topology creates.
- **structure ratio** = wall / serial_equiv: the effect of *how the work is arranged* (overlap, batching, barriers).

The wall ratio vs T1 equals the demand ratio × the structure ratio (relative to T1's). A topology effect is claimed only for the structure ratio. A latency change that comes with a demand ratio ≠ 1 is reported as a demand effect.

The model is valid only if its fit on isolated requests has R² ≥ 0.9 (B00 check V-cost); otherwise the decomposition is reported as unavailable.

## 5b. Quality protocol (B05; T16-D10)

- **Final answer** (`src/e16/answers.py`, no gold access): MAFB's rule on the last round.
  - accept → the candidate;
  - revise → the verifier's answer;
  - reject → no answer.
  - With k candidates, accept takes the verdict's own answer if present, else the majority of the normalised candidate answers (ties → lowest branch).
- **Scoring:** E1's unchanged evaluator (math numeric EM; QA SQuAD EM and F1), run locally only. Gold answers are never synced to the GPU node.
- **Validity gate** (B00 natural pilot), for every pilot topology:
  - extractable final answers ≥ 0.90;
  - verifier JSON parsed ≥ 0.95.

  If this fails, B05 is not frozen and not run; the other blocks continue.

## 6. B00: validation and pilot (19 runs, ≈ 45 min GPU)

| # | Run | Checks |
|---|---|---|
| V1–V4 | T1, T2k4, T2k4 partition, T3n2 at D-heavy, 3 workflows, seed 900 | ledger graph = spec (calls, depends_on, depth); output tokens exact; cached_tokens present; gpu.csv at ≈ 100 ms; poller at ≈ 0.25 s; resets succeed; branches really overlap (peak in-flight = k) |
| V5–V6 | T1 D-heavy, 5 workflows, with samplers off vs on | sampler overhead on wall < 2% |
| V7a–b | T3n3 unmatched, Loop point, P3 and P0, 3 workflows | the worst B03 prompts run; P3 append-only reuse (check V-cache) |
| P1–P6 | D-heavy: T1, T2k2, T2k4, T2k8, T3n2, T3n3; 10 workflows; seed 901 | effect sizes and spread; the §3 rules; KV peak; k = 8 health |
| P7–P8 | D-light: T1, T2k4; 10 workflows | the decode-light contrast exists |
| P9–P11 | natural: T1, T2k4 redundant, T3n2 on 10 real tasks (5 math, 5 QA) | natural token lengths and durations to size B05; JSON validity; loop revision behaviour |

Pilot data are never pooled with B01–B05.

## 7. Measurements and their limits

| Owner's list | Source | Limitation |
|---|---|---|
| End-to-end workflow latency | client wall per workflow | client-side; node-local, so there is no network hop |
| Per-agent TTFT and latency | ledger (streaming) | TTFT is time to the first content token |
| Input / output tokens | server `usage` | exact |
| GPU utilization | nvidia-smi `utilization.gpu` at 100 ms | the fraction of time a kernel runs, **not** SM occupancy or tensor throughput; the driver's averaging window is coarser than 100 ms; RTX 3090 has no DCGM profiling metrics here |
| GPU memory | nvidia-smi `memory.used` | constant: vLLM preallocates 80% |
| KV utilization | `/metrics` gauge at 0.25 s + ledger bound | short peaks between polls can be missed; the bound is an over-estimate (it ignores shared blocks) |
| Prefix-cache hit rate | ledger `cached_tokens` / input | client-reported per request. The engine counters measure lookups and failed validation under pressure (E1.5s E16-D08) |
| Peak concurrent requests | ledger in-flight counter | exact within the workflow |
| Prefill / decode throughput | ledger (TTFT ≈ prefill + queue; t_first → t_end decode) and server histogram deltas | per-request split is client-inferred; server-side split is per run only |
| Critical-path time | dependency graph + service times | excludes client gaps, which are reported as orchestration_s |
| GPU time per workflow | wall (exclusive GPU) and GPU-busy seconds | busy seconds inherit the utilization metric's limits |
| Answer quality | E1 evaluator (math EM, QA EM/F1) on B05 | real tasks only; n = 120 has low power; synthetic runs are never scored |

**Other limits:**
- fixed-length synthetic outputs are not meaningful text;
- T = 0 outputs in the natural regime are reproducible only up to numerical non-determinism (E1: 2/120 differed);
- one GPU and one model, so results describe a 7B model on a 24 GB consumer GPU;
- max-model-len 4,096 bounds loop depth and context;
- a single session means the conclusions say nothing about multi-tenant serving, which is E1.5 territory.

## 8. Run count and GPU time

Per-workflow estimates come from E1 (ITL ≈ 20 ms at batch 1; ≈ 1.2× at batch 3–4, W3) and E1.5s isolated runs (W0 4.36 s for 192 output tokens).

| Block | Runs | Workflows | Est. GPU time |
|---|---|---|---|
| B00 | 17 | 9 × 3–10 + 3 × 10 real | ≈ 0.75 h |
| B01 | 15 | 300 at ≈ 8–25 s | ≈ 1.6 h |
| B02 | 15 | 300 at ≈ 3–10 s | ≈ 0.8 h |
| B03 | 18 | 360 at ≈ 4–15 s | ≈ 1.0 h |
| B04 | 15 | 300 at ≈ 8–25 s | ≈ 1.4 h |
| **Core B00–B04** | **80** | | **≈ 5.5 h** (+ ≈ 0.5 h for sync and fetch) |
| B05 (conditional) | 3 | 360 real at ≈ 8–15 s | ≈ 1.3 h |
| **Total** | **83** | | **≈ 7–7.5 GPU-h** |

CPU work after approval (B00-I): copy and adapt run_block, preflight (S-orig, length check P6) and segment script; write the manifest generator and the analysis. About 2 h.
