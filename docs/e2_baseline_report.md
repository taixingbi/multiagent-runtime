# E2: Multi-GPU multi-agent placement, baseline evaluation (gate G-E2-baseline)

**Date:** 2026-12-08 (all times ET, from `date` on the Mac controller).

**Protocol:** `docs/e2_experimental_protocol.md` §1–11 plus Amendment 1 (§12), frozen in commit 6a9a8e6 before any confirmatory data.

**Data:**
- raw runs: `results/e2/raw/main/` (38 runs);
- GPU-2 power samples: `results/e2/raw/_gpu2/`;
- tables: `results/e2/tables/e2_main.json` and `results/e2/tables/e2_workflows.csv`;
- figures: `results/e2/figures/`.

Everything here is produced by `scripts/e2_analyze.py`.

**Stop point:** dynamic scheduling was not implemented, and E3 KV transfer was not started.

## 1. Summary

- **Scope.** 672 workflows ran across 19 cells and 53 cell × placement rows. There were 0 failed requests, 0 retries and 0 runs dropped for budget.
- **Co-location (B1) is the right placement for almost every workload.** It wins or ties in 16 of the 18 cells that had a multi-GPU placement. This covers every serial chain (T1, T3), every decode-bound fan-out (T2 k = 2/4/8/16, T4), the straggler and skew cells, and the natural HotpotQA cell. In those cells, spreading over two GPUs costs 0.5–6% wall time and 7–71% more busy GPU-seconds.
- **Multi-GPU wins only when a parallel stage is prefill-heavy.** These are map-reduce stages with long, distinct per-branch inputs:

  | Cell | Wall vs B1-G1 (95% CI) | SLO-tight attainment |
  |---|---|---|
  | MR k = 4 | 0.860 (0.859–0.861) | 0% → 100% |
  | MR k = 8 | 0.776 (0.775–0.778) | 0% → 100% |

  Active energy rises 6–9% for these gains. That is 89–199 J per second saved. Total two-board energy is flat or lower, at 0.94–1.00.
- **The decode-split bound held, and in practice the gain was negative.**
  - Splitting k decode branches across two GPUs lowers the decode step by 2–7%, in line with the V01 bound s(k)/s(k/2) − 1.
  - However, the second GPU must first prefill the shared prefix cold. As a result, the parallel stage under B3 took 1.01–1.15× as long as under B1-G1 in every decode-bound T2 cell.
  - The bound was not refuted.
- **Amended gate, as frozen: GO, by a thin margin.**
  - **Opportunity** holds: there are 2 cells with a meaningful gain and 15 cells where co-location is preferred.
  - **Headroom:** the static selector captures **88.4%** of the oracle gain (3.26 of 3.69 s), just below the 90% threshold.
  - **Where the leftover headroom comes from:** almost all of the uncaptured 0.43 s sits in cells where the best multi-GPU placement beats B1-G1 by under 2%: warm-both L = 2,048 (0.982), skewed (0.994), straggler (0.998) and L = 256 (0.996). A further 0.07 s comes from B2 vs B3 in the MR cells.
- **Recommendation: do not build a general dynamic scheduler.**
  - Adopt the static rule as the baseline: co-locate by default; split only prefill-heavy map-reduce stages.
  - If a follow-up is wanted, limit it to a narrow, cache-aware tie-break study (§7).

## 2. Time and GPU consumption (measured)

| Phase | Start → end | Duration | Counted in the 3 h / 6 GPU-h cap |
|---|---|---|---|
| Environment preparation on node-2: build `e2vllm0171`, stop the owner's server, start the E2 server, network test | 07:31:36 → 07:49:41 | 18 min 05 s | no (reported separately, D4) |
| V01 validation | 07:50:21 → 07:57:17 | 416 s | yes |
| Confirmatory matrix M1–M6 | 07:58:07 → 09:57:51 | 7,184 s (1 h 59 min 44 s) | yes |
| Analysis (CPU only) | 09:58 → 10:05 | about 7 min | no |
| Restoring node-2 to the owner's deployment | 09:58:34 → 10:00:51 (server ready) | 2 min 17 s | no |

- **Benchmark wall (V01 + matrix): 7,600 s = 2.11 h of the 3.0 h cap.**
- **Reserved GPU-hours:** 2 GPUs × 2.11 h = **4.22 GPU-h of 6.0**.
- **Sum of run-level walls** from `progress.jsonl` (excluding inter-run gaps): 7,553 s.
- **Predicted vs actual:** the matrix was predicted to take 7,384 s with `budget_model_v01` and took 7,184 s, a factor of 0.973.

**Owner's node-2 service outage.** gpu-node-2's own server was down from 07:38:34 (stopped) to 10:00:51 (restored and ready): **2 h 22 min 17 s**. gpu-node-1 was never restarted or reconfigured. Its server, PID 171246, ran throughout.

| Block | Runs | Started at |
|---|---|---|
| M1 | 14 | 07:58:07 |
| M2 | 6 | 08:44:51 |
| M3 | 4 | 09:01:28 |
| M4 | 6 | 09:22:07 |
| M5 | 6 | 09:34:39 |
| M6 | 2 | 09:49:50 |

The matrix ended at 09:57:51.

## 3. Configuration changes

| Item | State |
|---|---|
| gpu-node-1 | No change: vLLM 0.17.1, PID 171246, same flags. |
| gpu-node-2 conda env `e2vllm0171` | **New**, built from node-1's exact `pip freeze`, and **left in place** (about 8 GB on disk). It can be removed with `conda env remove -n e2vllm0171`. The owner's `vllm` (0.34.0) and `vllm0171` envs were not modified. |
| gpu-node-2 helper files | **New**, left in place: `~/e2_serve.sh`, `~/e2_env_build.sh` and its log, `~/e2_requirements_node1.txt`, the `~/vllm_e2_*.log` files, and the `~/e2_gpu2_*.csv` power samples (copied into the repo). |
| gpu-node-2 server during E2 | vLLM 0.17.1, block 16, gpu-memory-utilization 0.80, 4,662 KV blocks, prefix caching on, chunked prefill 2,048, `VLLM_SERVER_DEV_MODE=1`. This was identical to node-1 (V01). |
| gpu-node-2 server after E2 | **Restored** with the owner's exact command, recorded in `results/e2/config/node2_original_launch.txt`: env `vllm`, 0.34.0, gpu-memory-utilization 0.85, max length 4,096, `HF_HUB_OFFLINE=1`, log `~/vllm.log`. |
| `~/vllm.log` | Overwritten by the relaunch, which is what the owner's command does. The owner's original log from 12-07 was first backed up, byte-identical, to `~/vllm.qwen034_20261207.log`. |
| Network | Wired 10.10.10.x only, unchanged: 941 Mbit/s each direction, RTT 0.38 / 0.42 ms (`results/e2/config/network.json`). |

**Checks after the restore:**
- `/version` returns 0.34.0, and `/v1/models` returns Qwen2.5-7B-Instruct with max_model_len 4,096.
- Prefix caching is on, and the tokenizer probe matched.
- The non-default arguments in the log are exactly the owner's.

**One difference from the original deployment:** the KV pool is now **81,920 tokens**, against 74,752 in the 12-07 log.
- Same command, same free memory (23.21 GiB) and same memory target (20.03 GiB).
- At startup, vLLM 0.34 measured peak activation memory at 0.24 GiB this time, against 1.0 GiB on 12-07, so it gave the KV cache more room.
- This was not caused by a configuration change.
- To recover the exact 12-07 pool, restart the server once more.

## 4. Results by hypothesis

The numbers below are medians of paired ratios against B1-G1 for the same task and seed, with 95% bootstrap CIs, n = 12 per row (24 for M6). Predictions come from `budget_model_v01` (§12.3).

| H | Rule (frozen) | Measured | Prediction | Verdict |
|---|---|---|---|---|
| H1 serial: distribution only costs | ratio > 1 and CI lower > 1 in every serial cell | B2/B1: T1 light 1.035; T3 n = 4 1.030; T1 L = 2,048 1.058; T1 L = 2,048 warm-G1 1.062 | 1.031–1.061 | **Supported** |
| H2 decode-bound fan-out: no gain ≥ 3% | B3/B1 CI lower > 0.97 in every cell | k2 1.011, k4 1.014, k8 1.019, k4 light 1.039, T4 1.019 | 1.007–1.047 | **Supported** (not refuted) |
| H3 distribution raises active energy | active-energy CI lower > 1 in ≥ 90% of multi-GPU rows | 88% (29/33). Busy GPU-s ratio 1.03–1.71 | | **Not supported**, by a board artefact. The 4 exceptions are serial-chain B2 rows (0.80–0.91). Node-2's board does the same work on 4–8% less active energy (B1-G2/B1-G1 = 0.92–0.96), so serial chains that move half their work to G2 read lower. Busy GPU-s and total two-board energy are > 1 in all 4 rows (1.03–1.14). |
| H4 prefill-heavy map-reduce gains | k8 ≤ 0.90 and k4 ≤ 0.95, CIs below | B3/B1: k4 0.864 (0.863–0.865); k8 0.780 (0.779–0.781) | 0.868 / 0.784 | **Supported**, within 0.5% of prediction |
| H5 redundant prefill | median abs. error vs the model ≤ 10% | median abs. relative error 6.1%. About one shared prefix per extra GPU touched (e.g. 1,664 vs 1,772 tokens for T2 L = 800) | | **Supported** |
| H6 straggler and skew: no static gain > 3% | CI lower > 0.97 | B3/B1: skewed 0.994, straggler 0.998 | 0.998 | **Supported** |
| H7 warm affinity | warm-G1 minus warm-both ≥ 0.02, CI > 0 | +0.049 (0.048–0.050). B3: warm-G1 1.033 vs warm-both 0.984 | +0.043 | **Supported** |
| H8 B3 ≥ B2 | B3/B2 ≤ 1.01 in every cell | max 1.0071 (natural); serial cells 0.94–0.97 | | **Supported** |
| X1 exploratory k = 16 | no rule | B3/B1 1.022 (1.020–1.026) | 1.027 | Co-location still wins at k = 16 |

**M6, natural HotpotQA (T2 k = 4).**
- B2/B1 1.026; B3/B1 1.034.
- Answer quality is unaffected by placement: 11/24 correct under each of B1-G1, B2 and B3, and the same verdict on every task.
- SLO-tight attainment: 33% for B1-G1 against 29% (B2) and 33% (B3).

**Decode-split bound (D8).**

| k | Decode step, B1-G1 → B3 | Step gain | V01 bound |
|---|---|---|---|
| 2 | 20.16 → 19.98 ms | 0.9% | −0.3% (+2 pt margin) |
| 4 | 20.43 → 20.03 ms | 1.9% | 1.2% |
| 8 | 21.15 → 20.40 ms | 3.5% | 2.1% |
| 16 | 22.61 → 21.06 ms | 6.9% | 6.7% |

- Every step gain is within its bound plus the 2-point margin.
- The executor phase, which includes the second GPU's cold prefill of the shared prefix, was never faster: B3/B1 = 1.014, 1.023, 1.045 and 1.073 for k = 2/4/8/16.
- The bound is **not refuted**, and the P0 claim stands that splitting decode across GPUs gains at most a few percent.

## 5. Amended gate (§12.2), evaluated as frozen

| Axis | Finding |
|---|---|
| (a) Latency | Meaningful gain only in MR k4 and MR k8, where both CIs are well below 0.95. Co-location is preferred in 15 cells. |
| (b) Resource efficiency | Multi-GPU costs 1.03–1.71× busy GPU-seconds. Total two-board energy is 1.03–1.34× except in MR, where it is 0.94–1.01 because the shorter wall cuts the idle draw of both boards. |
| (c) SLO attainment | SLO-tight (0.90× the B1-G1 median) goes from 0% to 100% in both MR cells and is 0% everywhere else, including the natural cell. |
| (d) Pareto | In MR, B1-G1 and B2/B3 are all Pareto-optimal: a latency–energy trade at 89–199 J per second saved. In every decode-bound cell, B1-G1 dominates. |

| Criterion | Result |
|---|---|
| 1. Opportunity (≥ 1 meaningful-gain cell and ≥ 1 co-location cell) | **Met** |
| 2. Headroom (static selector captures < 90% of the oracle gain) | **Met: 88.4%** (selector 3.265 s of oracle 3.695 s, summed per-cell median gains) |
| **Decision** | **GO** (formal) |

**Sensitivity, not part of the frozen rule.** The remaining 11.6% of headroom does not come from a workload the selector misjudges:
- 0.37 s comes from four cells where the best multi-GPU placement is ahead of B1-G1 by 0.2–1.8%.
- 0.07 s comes from the selector choosing B3 over B2 in MR (0.864 vs 0.860).

If the oracle counted only gains of at least 2%, the selector would capture about 98% of it, and the outcome would be NO-GO for a dynamic mechanism.

The formal GO therefore rests on a sub-2% effect, and that is how it should be read.

## 6. Other findings

- **Orchestration overhead** is at most 11 ms per workflow (median) on synthetic cells. Client-counted uncached tokens equal the server's `local_compute` counter exactly on both GPUs.
- **Hardware asymmetry.** For the same work, node-2's RTX 3090 is about 1% faster (B1-G2/B1-G1 wall = 0.99) and draws less power: idle 9.7 W against 29.6 W, active energy 0.92–0.96×. This is a property of the boards, not of placement. B1-G2 was not given to the selector or the oracle.
- **The warm cache matters more than the placement.** Warming the prefix on both GPUs turns the L = 2,048 split from 1.031 into 0.982 (H7). A small cache-aware effect exists, but it is about 2%.

**Network numbers for E3** (`results/e2/config/network.json`).
- Measured: TCP throughput 941 Mbit/s each direction; RTT 0.38 / 0.42 ms.
- Estimates, derived rather than measured:
  - Moving a Qwen2.5-7B fp16 KV cache would take about 0.49 ms per token over this link.
  - Recomputing it takes about 0.20 ms per token.
  - So on the current 1 Gbps link, KV transfer is about 2.4–2.7× slower than recomputing.

## 7. Recommendation

1. **Accept the E2 baseline.** Co-location is the default. Static B3, which splits only prefill-heavy map-reduce stages, is the recommended production rule. It captures 88% of all measured headroom and about 98% of every gain of 2% or more.
2. **Do not start a general dynamic-placement scheduler on this evidence.**
   - The frozen gate is formally GO, but the headroom above the static rule is under 0.5 s in total across 18 cells.
   - If the owner wants to use the GO, the only defensible scope is a **narrow follow-up**:
     - a runtime check for prefill-heavy stages (uncached input tokens per branch against decode budget);
     - cache-aware tie-breaking where the prefix is already warm on both GPUs.
   - It should be judged against static B3, not B1.
3. **E3 KV transfer:** on the current 1 Gbps link, the estimates in §6 make transfer slower than recomputing. E3 should not be started unless the hardware changes (faster link) or the target becomes cross-node capacity rather than latency.
4. **Housekeeping on node-2** (owner's decision):
   - remove the `e2vllm0171` env and the `~/e2_*` files if they are no longer wanted;
   - optionally restart the owner's server to recover the 12-07 KV pool size.

## 8. Deviations

- None from the frozen protocol.
- Two cosmetic figure fixes were made after the first analysis pass:
  - fig1's x-range starts at 0.7;
  - fig2 now shows the MR, warm-both and natural cells.
  No number changed.
