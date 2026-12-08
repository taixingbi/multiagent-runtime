# E1.8-Context Pilot Report: Context Growth, Compression and Prefix Caching in Loop Workflows

2026-12-07. Platform 3, `multiagent-runtime`.
- **Protocol:** `e1_8_context_protocol.md` with Amendment 1, frozen in `cfd32cd` before any GPU data. The P0 version is `8c0d85c`.
- **Literature:** `e1_8_context_literature_review.md`.
- **Data:** `results/e1_8c/raw/{val/V01C, val/V01N, pilot/P01C, pilot/P01N}/`.
- **Analysis:** `scripts/e18c_analyze.py` → `results/e1_8c/tables/pilot.json`, `pilot_workflows.csv`, `results/e1_8c/figures/fig1–fig6`.

**Verdict at the pilot gate: NO-GO for context compression,** under both frozen rules.
- **Efficiency:** no compression or windowing strategy was faster than the optimized full history (A2) in any cell.
- **Capacity:** A2 itself completed 24 of 24 natural 8-round workflows. Compression had no completion to add.
- **The capacity gain against the original layout A is real and large, but all of it comes from removing repeated role instructions (A2), not from compression.**

## 1. Time and GPU (measured)

| Stage | ET | Duration | GPU |
|---|---|---|---|
| P0: literature, implementation review, protocol | 20:31–20:36 | 5 min | none |
| Amendment 1, context module, runner, tests, freeze | 20:39–20:42 | 3 min | none |
| V01C + V01N validation (17 workflows) | 20:42:25–20:50:19 | 7.9 min | gpu-node-1 |
| P01C controlled pilot (66 workflows) | 20:50:51–21:22:27 | 31.6 min (1,895 s) | gpu-node-1 |
| P01N natural pilot (120 workflows) | 21:22:32–22:11:18 | 48.7 min (2,919 s) | gpu-node-1 |
| Analysis, figures, reports | 22:11–22:22 | 11 min | none |

- **GPU time used:** 5,287 s = **1.47 GPU-h** of the 2.0 cap; the 1.9 h stop rule was not reached.
- **Errors:** 0 errors in 203 workflows. Context overflows are designed outcomes and are recorded.
- **Serving:** S-orig unchanged, no restart. Nothing was pushed.

## 2. Validation (V01, all checks pass)

| Check | Result |
|---|---|
| Errors | 0 |
| Cache reuse under A | Every call reuses the previous prompt |
| Reuse after a compression | The never-compressed prefix (system + task + planner turn; 800 tokens controlled) is reused |
| Server `local_cache_hit` vs client Σ `cached_tokens` | Equal in every workflow (one 3-token difference) |
| Overflow round at n = 8, high growth (measured) | A after round 4, A2 after round 7 |

## 3. Results: controlled regime (3 paired seeds; 2 for the hybrid)

**Growth per round** (fig. 1; median executor prompt tokens):

| Setting | A | A2 |
|---|---|---|
| High growth | about 760 tokens per round | about 390 |
| Low growth | about 540 | about 165 |

**Strategies vs A2** (median paired Δe2e where both complete; all 3 seeds in parentheses):

| Cell | A vs A2 (instructions) | B1 window | C2 periodic | D80 threshold | D60 threshold |
|---|---|---|---|---|---|
| loop_hi n = 2 | +0.7% (+0.7, +0.3, +0.7) | 0.0% | −0.1% (no compression yet) | +0.1% (not triggered) | — |
| loop_hi n = 4 | +1.3% (1.4, 1.3, 1.3) | +1.0% | **+9.5%** (9.7, 9.5, 9.5) | +0.1% (not triggered) | — |
| loop_lo n = 8 | A overflows (round 6) | — | **+43%** | +0.3% (not triggered) | **+15%** |
| hyb_hi n = 4 | +2.0% | — | **+14.4%** | — | — |
| loop_hi n = 8 | A overflows (round 4) | A2 overflows (round 7), so no paired contrast | | | |

**loop_hi n = 8**, where only the compression strategies complete:

| Strategy | Rounds | e2e | Computed prompt tokens (server) | Code retained |
|---|---|---|---|---|
| A | 4 | 29.2 s | 2,695 | 3/3 |
| A2 | 7 | 48.4 s | 1,846 | 3/3 |
| B1 | 8 | 55.4 s | 5,939 | 1/3 |
| D80 | 8 | 57.6 s | 2,848 | 1/3 |
| C2 | 8 | 62.7 s | 3,900 | 1/3 |

**Hypotheses (controlled):**
- **H1(a), append-only maximizes reuse: supported for append-only layouts, and A2 (also append-only) beats A.** The cached fraction at loop_hi n = 4 is A2 0.90, A 0.87, D80 0.90, C2 0.83, B1 0.77.
- **H1(b), decode cost grows meaningfully with context: not supported.**
  - Under A, the executor decode step rose from 20.01 to 20.30 ms (+1.4%) as the prompt grew from about 1,000 to about 3,300 tokens.
  - Under A2: 20.01 to 20.15 ms.
  - The criterion was ≥ 5%.
- **H2, compression invalidates cached prefixes: supported.**
  - The first call after a change computes 324–344 uncached tokens (C2, D60, D80) and 555 (B1), against **48–49** for A2 at the same call.
  - Summaries cost 2.59 s each (128 forced tokens; their own prompt was 97% cached).
- **Compression increased total computation.** Every compressing workflow computed **more** prompt tokens than A2 on the same input (fig. 4: savings −380 to −3,000 tokens). The reconstruction and summarizer prefill outweigh the shortened context, because A2's history was cached anyway.
- **H3, break-even: not found** (fig. 6). Wherever A2 completes, every strategy is ≥ A2. The gap grows with compression frequency (C2 > D60 > D80) and is largest when outputs are short (low growth: +43%), because a summary costs the same while the rounds are cheap.
- **H4, threshold beats periodic: supported as a relative statement.** D80 beat C2 in 3 of 4 comparable cells, and D60 beat C2 at loop_lo. But that is because D compresses **less often** or never. Neither beats A2.

**Measurement flaw (disclosed).** In the hybrid, round 1's code was planted in per-branch notes. As in E1.6's T4, branch notes are not part of the shared history, so no strategy could retain it: A and A2 also read 0. **Hybrid retention is not measurable in this pilot.** Hybrid latency and token results are unaffected.

## 4. Results: natural regime (24 tasks, 12 GSM8K + 12 HotpotQA, 8 rounds, one run each)

| Strategy | Completed 8 rounds | Accuracy (overflow = wrong) | Accuracy (last completed round) | Code retained | Median e2e | Peak prompt (median) | Summaries |
|---|---|---|---|---|---|---|---|
| A | **0 / 24** (overflow after 3–6 rounds; median 4.5) | 0% | 62.5% | 91.7% | 16.4 s (partial) | 3,849 | 0 |
| **A2** | **24 / 24** | **70.8%** | 70.8% | **100%** | **20.4 s** | 2,885 | 0 |
| B1 | 24 / 24 | 66.7% | 66.7% | **0%** | 21.1 s (+0.9% vs A2) | 1,721 | 0 |
| D80 | 24 / 24 | 66.7% | 66.7% | 95.8% | 22.8 s (+0.3% median; triggered in 10/24) | 2,828 | 0.46 per workflow |
| C2 | 24 / 24 | 66.7% | 66.7% | 45.8% | 37.5 s (**+82%**) | 2,063 | 3 (5.1 s each, 256 tokens) |

- **Accuracy vs A2:** each compression strategy has 0 tasks right where A2 is wrong and 1 task wrong where A2 is right (McNemar p = 1.0). With 24 tasks, no difference under about 25 points is detectable.
- **A vs A2:** 17 vs 0 discordant (p = 1.5e-5) on the overflow-as-wrong measure. That is entirely completion: A completes 0 of 24.
- **Energy (median per workflow, coarse):** A2 6.4 kJ, B1 6.6, D80 7.1, C2 11.8.

## 5. Decision rules applied (frozen, §11.4)

| Rule | Result |
|---|---|
| Efficiency GO (S vs A2 ≤ −5%, all seeds, retention and accuracy kept) | **Not met in any cell.** The best is B1 or C2 at n = 2 (≈ 0%, no compression yet) |
| Capacity GO (A2 completes < 90% of natural tasks) | **Not applicable: A2 completed 100%** |
| Capacity rule against A (reported, not attributed to compression) | Met by A2, B1, C2 and D80 alike (A completes 0%). The gain is produced by A2's instruction removal; every compression strategy is ≤ A2 in accuracy, retention and e2e |
| H4 | D80 > C2 in 3 of 4 cells; D60 > C2 in 1 of 1 (relative only) |
| **Verdict** | **NO-GO** |

## 6. Measured vs inferred

| Claim | Tier |
|---|---|
| Timings, token counts, completion, accuracy, retention | Measured |
| The prefix (system + task + planner turn) survives compression; the reconstruction cost | Measured (`cached_tokens`, server counters, which agree exactly) |
| "Cached history costs almost nothing per call" | Inferred from the cost model and the measured uncached tokens; consistent with A2 ≈ A in latency |
| Why A2 recovers capacity: about 440 tokens per round of repeated MAFB templates in P3 | Measured growth difference; the cause is by construction |

## 7. Limitations

- **One stack:** one 7B model, one GPU, vLLM 0.17.1 S-orig, one session, 4,096-token context. The KV cache never binds, so KV-memory benefits of compression cannot appear.
- **Controlled outputs** are fixed-length synthetic text. Their summaries are content-poor (retention 0–33% for C2 and D), which may understate a summarizer's retention on meaningful text. In the natural regime, C2 kept 46%.
- **Natural regime:** 24 tasks, one run, so accuracy is descriptive only.
- **Loop behavior:** loops run a fixed n regardless of the verifier's verdict, as in E1.6.
- **Summarizer:** the same 7B model with a fixed instruction. Natural summaries hit the 256-token cap (5.1 s each). Shorter or learned compressors are untested.
- **A2's reference line is one specific wording.** A2's role adherence was not measured separately; its accuracy (70.8%) is the only check.
- **Hybrid retention probe invalid** (§3).
- **Energy:** nvidia-smi `power.draw` (about 1 s averaging) is coarse.
- **The 4,096-token limit decides capacity here.** With longer contexts, the A2 vs compression comparison would shift toward more rounds before any compression is needed. KV-bound multi-session regimes are out of scope.
