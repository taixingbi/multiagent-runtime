# E1.7-Prefix Pilot Report: Shared-Prefix Scheduling for Parallel Executors

2026-12-07. Platform 3, `multiagent-runtime`.

- **Protocol:** `e1_7_prefix_protocol.md`, frozen in commit `f8b97a6` before any GPU data.
- **Literature and implementation review:** `e1_7_prefix_literature_review.md`.
- **Data:**
  - `results/e1_7p/raw/{val/V01, pilot/P01}/`;
  - analysis `results/e1_7p/tables/P01.json` and `P01_executions.csv` (`scripts/e17p_analyze.py`);
  - figures `results/e1_7p/figures/`.

**Verdict at the pilot gate: NO-GO** (frozen rule, §7 of the protocol).
- Neither proactive strategy (B, C) beats vLLM's default direct submission (A) in any cell.
- Both are slower, by a small but consistent margin.
- vLLM 0.17.1 already computes a cold shared prefix once when parallel Executors are submitted together.

## 1. Time and GPU (measured)

| Step | Start–end (ET) | Duration | GPU |
|---|---|---|---|
| CPU preparation: vLLM source and doc review, E1.6 re-check, runner, mock test, protocol freeze | 19:15–19:21 | 6 min | none |
| S-orig check: args, one GPU process, 0 running/waiting, external occupant released | 19:21 | < 1 min | read-only |
| V01 validation (10 executions) | 19:21:20–19:21:54 | 34 s | gpu-node-1 |
| P01 pilot (450 executions) | 19:22:32–19:50:24 | 1,671 s (27.9 min) | gpu-node-1 |
| Analysis, figures, reports | 19:50–19:58 | 8 min | none |

- **GPU time used:** 1,705 s ≈ **0.47 GPU-h** of the 2 GPU-h budget, counted as runner wall time including the untimed `/tokenize` calibration.
- **Failures and server:** 0 failed requests, 0 preemptions, no server restart.
- **Serving mode:** S-orig throughout; nothing was changed, so nothing needed restoring.

## 2. Integrity checks (all pass)

| Check | Result |
|---|---|
| Executions | 450 of 450 OK (9 cells × 10 reps × 5 strategies) |
| Identical Executor prompts across strategies within a cell | 90 of 90 cells |
| Measured shared prefix vs target | Within ±2 tokens of 256 / 1,024 / 2,048 |
| C and D Executors reuse the full aligned prefix | All |
| X Executors reuse nothing (`cache_salt`) | All: 0 cached tokens |
| Server `local_cache_hit` vs client Σ `cached_tokens` | Identical in every execution (max relative error 0.0) |
| Cache state | `reset_prefix_cache` before every execution; planner prompts share no prefix with Executors |

**Telemetry note (measured).** `vllm:iteration_tokens_total` counts scheduled prompt tokens whether or not they are cache hits: X equals A despite 3,024 more computed tokens in V01. It is therefore **not** used as evidence of computation. Computation is measured with `prompt_tokens_by_source[local_compute]`, cross-checked against the client's per-request `cached_tokens`.

**Energy data quality (measured).** nvidia-smi `power.draw` is averaged over about 1 s and updates about every 0.5 s.
- Median mean power by position in the shuffled order: 298.7 W for the first execution of a cell (after calibration idle), against 307.7–308.1 W for the others.
- Order was randomised, so this adds noise, not bias. Per-execution energy for 2–4 s workflows is still coarse; latency and token counts are the primary measures.

## 3. Results

**Redundant prefill (RQ-P1, RQ-P2)** is the computed Executor-phase prompt tokens minus the minimum: the prefix once, plus each branch's unique suffix.

| Cell | A: redundant tokens | X: redundant tokens (no sharing) | A: Executor hit rate | C: Executor hit rate |
|---|---|---|---|---|
| k2, L256 | 0 | 256 | 0.33 | 0.66 |
| k2, L1024 | 0 | 1,024 | 0.44 | 0.89 |
| k2, L2048 | 0 | 2,048 | 0.47 | 0.94 |
| k4, L256 | 0 | 768 | 0.50 | 0.66 |
| k4, L1024 | 0 | 3,072 | 0.67 | 0.89 |
| k4, L2048 | 0 | 6,144 | 0.71 | 0.94 |
| k8, L256 | 0 | 1,680 | 0.55 | 0.63 |
| k8, L1024 | 0 | 7,168 | 0.78 | 0.89 |
| k8, L2048 | 0 | 14,280 | 0.82 | 0.94 |

- Under the default (A), **no** shared-prefix token was computed more than once, in any of 90 cells (median and every rep).
- The total prompt tokens computed in the Executor phase, counting C's and D's warm-up, are **identical for A, B, C and D** (fig. 1).
- C's higher Executor hit rate only means the prefix was computed by a separate warm-up request instead of by Executor 0. **The hit rate went up; the computation did not go down** (fig. 2).
- X shows what vLLM's same-batch block reuse saves: up to 14,280 tokens per workflow at k = 8, L = 2,048.

**End-to-end latency (RQ-P3, primary)** is the median paired relative difference against A, n = 10 reps per cell, with the 95% bootstrap CI of the median:

| Cell | A e2e (s) | B | C | D (diagnostic) | X (diagnostic) |
|---|---|---|---|---|---|
| k2, L256 | 3.735 | +1.5% [1.0, 2.2] | +0.7% [0.2, 1.0] | −1.5% | +1.1% |
| k2, L1024 | 4.049 | +1.4% [1.0, 1.7] | +0.9% [0.7, 1.2] | −5.0% | +5.4% |
| k2, L2048 | 4.498 | +1.2% [0.9, 1.3] | +0.3% [0.1, 0.5] | −9.3% | +9.3% |
| k4, L256 | 2.560 | +1.0% [0.6, 3.0] | +0.3% [−0.5, 1.5] | −2.8% | +4.5% |
| k4, L1024 | 2.887 | +1.5% [1.1, 2.4] | +1.0% [0.2, 2.1] | −6.9% | +20.3% |
| k4, L2048 | 3.339 | +1.5% [1.2, 2.4] | +0.9% [0.6, 2.0] | −12.2% | +37.6% |
| k8, L256 | 2.070 | +2.0% [0.4, 3.1] | +1.5% [0.3, 2.3] | −2.0% | +16.6% |
| k8, L1024 | 2.378 | +2.5% [1.4, 3.3] | +2.2% [1.6, 3.8] | −8.9% | +60.3% |
| k8, L2048 | 2.821 | +2.1% [1.5, 2.7] | +1.9% [0.8, 2.5] | −13.8% | +103.2% |

- **B** is slower than A in 89 of 90 paired reps (Holm-adjusted sign test p = 0.035 in 8 of 9 cells; 0.19 in k8 L256). The gate wait (Executor 0's TTFT, 103–478 ms) is added to the critical path, while the other branches' saved prefill is already free under A.
- **C** is slower than A in 77 of 90 reps (median +0.3% to +2.2%; Holm-significant only in k8 L1024).
  - Its warm-up (64 / 221 / 417 ms for L = 256 / 1,024 / 2,048) does the same prefill that Executor 0 does inside A's batch.
  - It adds tokenization (11–25 ms) and an extra request round trip.
  - C's Executors then reach their first token much sooner (TTFT 76–262 ms against 137–666 ms for A), but the Executor prefill phase as a whole is 19–53 ms longer.
- **Energy (RQ-P3):** median paired change against A is B +1.0% to +2.6%, C 0.0% to +2.6%. Never lower.
- **No cell meets GO** (median ≤ −5%, p_Holm < 0.05, energy ≤ +2%).

**Where proactive scheduling would win (RQ-P4).**
- Only **D**, which precomputes the prefix *off* the measured path, is faster: −1.5% (k2, L256) up to −13.8% (k8, L2048), and it grows with L.
- D is an upper bound, not a strategy. It assumes the prefix is ready before the Planner finishes, but the Executors' shared prefix includes the Planner's output, so it cannot be precomputed in full before the Planner ends.
- The gain D measures is the prefill time of the prefix on the critical path; it is not redundancy.

**Other measures (medians):**
- **KV peak:** A, B, C and D are identical (0.010–0.046 of the pool). X reaches 0.237 at k8, L2048, because duplicate prefixes occupy separate blocks.
- **Decode throughput** over the Executor request span: C and D are higher than A (e.g. 261 vs 186 tok/s at k8, L2048), because all branches start decoding together after the warm-up. This is a property of the span definition, not a latency gain (fig. 3, fig. 4).
- **Orchestration overhead** outside the Executor phase: ≤ 0.2 ms for every strategy.

## 4. Measured vs inferred

| Claim | Tier |
|---|---|
| A computes no shared-prefix token more than once; A, B, C and D compute the same total prompt tokens | Measured: server counter and client `cached_tokens` agree exactly |
| B and C are slower than A by +0.3% to +2.5% | Measured, paired, 10 reps per cell |
| X's redundancy and slowdown | Measured |
| The mechanism: vLLM registers full prefix blocks at allocation, and later requests in the same scheduling step reuse them; the K/V is written in the same forward pass before attention | **Inferred** from source and the design doc (tier I); consistent with every measurement above |

## 5. Limitations

- **One stack:** one GPU, one 7B model, vLLM 0.17.1, S-orig (chunked prefill, 2,048-token step budget), one session.
- **Arrival pattern:** Executors were submitted from threads within about 1 ms of each other.
  - Strongly staggered arrivals (> one step apart) also hit the cache in vLLM: the prefix is then already computed. That case was not measured separately.
  - Engines without allocation-time block registration might behave differently; untested.
- **Synthetic outputs:** fixed-length, synthetic text. Quality is not relevant to this question and was not measured.
- **Short workflows:** 2–4.5 s, so 100 ms power sampling with about 1 s averaging limits per-execution energy precision.
- **Prefix length:** L ≤ 2,048 (the 4,096-token context limit).
- **Single-session only:** under multi-session load, the timing of prefix computation interacts with other requests. That regime was excluded by scope and is not covered.
