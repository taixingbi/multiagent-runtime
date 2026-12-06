# E1.5s Workload Definitions

Status: **draft for G-E1.5s-P0 approval.** All workloads use the E1/E1.5 three-stage sequential workflow (planner → executor → verifier, prompt layout P2, each child prompt extending its parent's), on Qwen2.5-7B-Instruct, vLLM 0.17.1, max model length 4,096. The only other structure used is WL-I, the existing E1.5 control (three independent requests per workflow), as the "no reuse" level. **No new workflow topology is introduced.**

## 1. Constraint: the context limit

All E1.5s runs stay at `--max-model-len 4096`, the S-orig and S-obs value. Measured E1.5 sizes:

| Document | Planner prompt | Verifier prompt (64-token outputs) |
|---|---|---|
| 2,400 words | 3,336 tokens | 3,579 tokens |
| 1,200 words | ≈ 1,700 tokens (estimate) | — |
| 600 words | ≈ 900 tokens (estimate) | — |

The verifier prompt grows by about the sum of earlier outputs plus about 115 template tokens. Every shape must satisfy verifier prompt + output ≤ 4,096. This rules out, for example, 2,400 words with 256-token outputs.

**Consequence:** "long context" in E1.5s means ≤ 4k tokens. Shifts to 16k–128k contexts are **out of scope** without a serving-config change (not requested).

## 2. Reference workload W0

| Parameter | W0 |
|---|---|
| Document | 1,200 words (E1.5 WL-C size; closed-loop KV cliff measured at c* = 38) |
| Output | 64 tokens per stage, fixed length |
| Classes | long only |
| Reuse | within-workflow prefix chain (P2); no cross-workflow sharing |
| Arrivals | Poisson, rate λ0 |
| Serving | S-obs (pool 4,662 blocks = 74,592 tokens) |

W0 sits in the middle of the feasible range, so input length can be shifted both up and down.

**Rule for λ0 (pre-registered, set in B00 on calibration seeds):**

- **Pilot:** native and a fixed limit L = 16 at λ ∈ {0.6, 0.9, 1.2, 1.5, 1.8} wf/s.
- **Choice:** λ0 is the **highest** pilot rate at which the fixed limit attains ≥ 85% SLO attainment while native attains ≤ 70%. If no rate qualifies, the qualifying rate closest to that boundary is chosen, and the reason is recorded.
- **Purpose:** admission control must be both necessary and sufficient at λ0. This avoids E1.5's WL-M confound, where every controller failed.

## 3. Offered-volume accounting

For a workload k, per workflow:

- V_total(k) = Σ over stages of (prompt tokens + output tokens);
- V_uncached(k) = Σ over stages of (prompt tokens − cached tokens at isolation) + output tokens, i.e. prefill compute plus decode;
- V_decode(k) = Σ over stages of output tokens.

All three are **measured** in B00 isolated runs (c = 1) for every shape; they are not estimated.

- **"Token-volume matched" rate:** λ_k = λ0 · V_total(W0) / V_total(k). This keeps offered total tokens per second equal to W0's.
- V_uncached and V_decode per second are reported for every workload as covariates. The point of the equal-volume workloads is precisely that these differ while V_total does not.

## 4. Stationary workloads (B01, B03): one dimension at a time

Rates are token-volume matched (§3) unless the dimension *is* the rate.

| ID | Dimension | Change from W0 | Rate | Expected pressure change (stated before data) |
|---|---|---|---|---|
| W0 | reference | — | λ0 | — |
| IN-S | input length ↓ | 600-word document | matched | smaller footprint → a fixed budget admits more workflows → more decode sequences |
| IN-L | input length ↑ | 2,400-word document (E1.5 WL-A) | matched | larger footprint → fewer admitted; nearer the KV cliff |
| OUT-M | output length ↑ | 256-token outputs | matched | decode-heavier per workflow; footprint up modestly |
| OUT-L | output length ↑↑ | 512-token outputs | matched | strongly decode-heavy |
| EQ-P | input/output ratio, prefill-heavy | 2,400 words, 16-token outputs | matched | same V_total, mostly prefill |
| EQ-D | input/output ratio, decode-heavy | 600 words, 384-token outputs | matched (≈ λ0) | same V_total, ≈6× decode tokens: **the equal-budget ≠ equal-pressure test** |
| OUT-U | output-length uncertainty | per-stage output drawn log-uniformly in [32, 512] tokens (hidden); the controller sees only the declared cap of 512 | matched on realized mean | estimates over-reserve by ≈3× on average; real KV use diverges from estimates |
| SH-50 | cross-workflow sharing | WL-B mechanism (`synthetic_w5`), 1,200 words total, 50% shared | matched | real KV < estimate (sharing not counted) → budget conservative |
| SH-90 | cross-workflow sharing ↑ | as SH-50, 90% shared | matched | strongly conservative budget |
| NR | no reuse | WL-I (three independent requests), 1,200 words | matched | recompute up; KV use per workflow > chain estimate |
| MIX-50 | composition | 50% short class (300 words) | matched | heterogeneous sizes; short-class latency |
| R-0.6 | rate ↓ | W0 shape | 0.6 λ0 | under-load: a budget is over-conservative only if it binds |
| R-1.3 | rate ↑ | W0 shape | 1.3 λ0 | overload: queueing; the controller must hold its limit |
| B-3 | burstiness | on/off MMPP, 60 s cycle, on for 15 s at 3 λ0, off at λ0/3 (mean λ0) | λ0 mean | transient overload |
| B-5 | burstiness ↑ | on for 9 s at 5 λ0, off at 0.294 λ0 (mean λ0) | λ0 mean | sharper bursts |

Lean option (§7): drop OUT-M, SH-50, R-0.6, B-3 and MIX-50, leaving 11 workloads.

## 5. KV-bound regime (B05, for H3)

| ID | Change | Why |
|---|---|---|
| KVB | W0 on S-cap-050 (pool 2,331 blocks = 37,296 tokens; an E1.5-validated serving mode) | At S-obs, decode contention binds before KV (E1.5). Halving the pool makes KV bind first, so KV telemetry *can* matter |

**Pre-registered check in B00 (pilot seed):** at the W0-calibrated fixed limit, KVB must reach peak KV ≥ 0.95 or show dependent-prefix evictions. Otherwise KVB uses IN-L on S-cap-050 instead, and the change is logged.

The pool change is an experimental intervention on serving configuration. **It requires explicit approval** (see `gate_report.md`).

## 6. Dynamic schedules (B02, B04)

Controllers are never reset at a transition. Every phase workload is one of the stationary workloads above, so each phase has a stationary reference measured on the same controller. Transition times are fixed and written in the manifest. They are **not** visible to any controller except the oracle.

**Phase timing:**

- **Two-phase schedules:** phase A 180 s, then phase B 240 s, then a 120 s drain cap. The transition is at t = 180 s.
- **S8 (gradual drift):** A for 120 s, a 180 s linear ramp, then B for 120 s. During the ramp, the parameters of each arrival are interpolated from its arrival time: document words, and rate through thinning.
- **S9 (oscillation):** A, B, A, B at 105 s each.

| ID | Transition | Phases | Tier |
|---|---|---|---|
| S1 | short → long context, abrupt | W0 → IN-L | core |
| S2 | long → short context, abrupt | IN-L → W0 | extension |
| S3 | prefill-heavy → decode-heavy | EQ-P → EQ-D | core |
| S4 | high reuse → low reuse | SH-90 → NR | core |
| S5 | low reuse → high reuse | NR → SH-90 | extension |
| S6 | homogeneous → heterogeneous | W0 → MIX-50 | extension |
| S7 | steady → burst | W0 → B-5 | core |
| S8 | gradual drift (same endpoints as S1) | W0 ⇢ IN-L | core |
| S9 | repeated oscillation | W0 ↔ EQ-D | extension |
| KV-S1 | short → long context, KV-bound | W0 → IN-L on S-cap-050 | B05 |

Lean option: S1, S4, S8 and KV-S1 only.

## 7. Seeds and data separation

| Purpose | Seeds | Workloads |
|---|---|---|
| Calibration of fixed controllers, λ0, adaptive tuning | 801, 802 | W0 only |
| Controller development and debugging | 811, 812 | W-dev only: 1,800 words, 128-token outputs, 25% short. **Never evaluated** |
| Oracle selection (diagnostic) | 821 | each non-W0 stationary workload |
| Confirmatory, stationary | 831, 832, 833 | all stationary workloads, matched traces across controllers |
| Confirmatory, dynamic | 841, 842, 843 | all schedules, matched traces across controllers |
| KV-bound | 851, 852, 853 | KVB, KV-S1 |
| Isolated baselines | 861–863 | every shape at c = 1 |

All seeds are disjoint from E1/E1.5 seeds (101–733). Controller order is rotated per seed.

## 8. SLOs

**Workflow SLO** = 4 × the median isolated (c = 1) end-to-end latency of that workflow's shape, measured in B00. This is the E1.5 rule, applied per shape. For OUT-U the SLO is per workflow: 4 × the isolated latency predicted from a linear fit of isolated latency on realized output tokens. The fit is made in B00 and frozen.

**Secondary request-level SLOs**, shape-independent and frozen in B00: TTFT ≤ 4 × isolated W0 median TTFT, and ITL p90 ≤ 4 × isolated W0 median ITL.

End-to-end latency is always measured from **arrival**, so it includes admission queueing.
