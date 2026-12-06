# E1.5s Experimental Protocol (v1, draft for G-E1.5s-P0)

Status: **proposed; frozen only on P0 approval.** This document refers to `workload_definitions.md` (workloads, seeds, SLOs) and `controller_design.md` (controllers, calibration, leakage rules).

## 1. Fixed conditions

- **Hardware and model:** gpu-node-1 only; Qwen2.5-7B-Instruct fp16; vLLM 0.17.1.
- **Serving:** **S-obs** for every block except B05; same flags as E1.5, max-model-len 4,096, APC on. B05 uses S-cap-050, which needs explicit approval. S-orig is restored at the end.
- **Client:** the E1.5 client and request body (sampling pins, streaming usage, fixed-output mode), with the load generator on gpu-node-1 as in E1.5.
- **Before every block:** preflight (idle and external-occupancy check, serving-argument match, tests, clean tree).
- **During runs:** GPU temperature and SM clock logged every second (`gpu.csv`). Controller order rotated per seed.
- **Off limits:** E1 and E1.5 files (immutable), E2, AWS, Bedrock, RL, new workflow topologies, and pushes.

## 2. Blocks

| Block | Gate phase | Purpose | GPU? |
|---|---|---|---|
| P0 | G-E1.5s-P0 | Evidence review, literature review, protocol (this document) | no |
| B00-I | before P1 | Instrumentation (§6), unit tests, manifest generator, **G-T2 telemetry validation on E1.5 raw data** | no |
| B00 | P1 | G-T2 live check on new shapes; isolated baselines for SLOs and volume accounting; λ0 pilot; KVB check | yes |
| B01-cal | P1 | Calibrate C1, C2 and C1b on W0 (seeds 801–802); freeze | yes |
| B01-orc | P1 | Oracle O1 budget per workload (seed 821), diagnostic | yes |
| B01 | P1 | Frozen-budget generalization: C0, C1, C1b, C2, O1 on every stationary workload (seeds 831–833) | yes |
| G-E1.5s-P1 | — | Generalization verdict (H1); decide the B02 scope (§8) | no |
| B03-tune | P2 | Tune the adaptive law on W0 (α, β with C3; θ_hi with C5); debug on W-dev | yes |
| B03 | P2 | C3, C3k, C4, C5 on every stationary workload (seeds 831–833), paired with B01 | yes |
| B02 / B04 | P2 | Dynamic schedules, all 9 controllers (seeds 841–843); recovery analysis | yes |
| B05 | P2 | KV-bound regime: KVB stationary and KV-S1 dynamic on S-cap-050 (seeds 851–853), all controllers | yes (restart) |
| G-E1.5s-P2 | — | Adaptation and observability verdicts (H2–H5); condition map | no |
| R | Final | Restore S-orig; preflight S-orig | yes (restart) |
| Final | G-E1.5s-Final | Statistics, report, literature re-check | no |

B02 (the dynamic experiments) and B04 (recovery analysis) share runs: B04 is the analysis of B02 data.

## 3. Metrics

**Per run:**

- workflow throughput and goodput (workflows within SLO per second of the offered period);
- SLO attainment = goodput / offered rate (comparable across rates);
- TTFT p50/p95/p99, ITL p50/p90, end-to-end workflow latency p50/p95/p99 from **arrival** (includes admission queue time);
- per-class latency and attainment, queue wait p50/p95/max;
- KV usage (mean, peak), prefix-cache hit ratio, preemptions, dependent-prefix evictions (from KV events, S-obs);
- scheduler overhead per decision.

**Time-resolved metrics (dynamic runs):** workflows are binned by **arrival time** into 15 s cohorts, and SLO attainment is computed per cohort.

**Steady state vs transient:**

- **pre-transition steady:** cohorts in [60 s, t_tr);
- **transient:** [t_tr, t_tr + 120 s);
- **settled:** [t_tr + 120 s, end of phase B).

**Pre-registered recovery criteria:**

- **Reference** R_B(c) = controller c's mean SLO attainment on the phase-B workload in the stationary confirmatory runs (B01/B03). R_B(O1) is the oracle reference.
- **Recovery time** T_rec(c): time from t_tr until the 30 s rolling cohort attainment first reaches ≥ R_B(c) − 0.10 and stays there for ≥ 60 s. If that never happens before phase B ends, T_rec is censored and reported as "> remaining time".
- **Transient loss** TL(c) = Σ over cohorts in [t_tr, t_tr + 120 s) of (R_B(c) − a(t)) × offered workflows in the cohort. It is in workflows and can be negative. TL*(c) uses R_B(O1) as the reference, which counts the cost of a poor settled level as well as a slow recovery.
- **Oscillation:** budget direction reversals per minute and the coefficient of variation of in-flight Σ f̂, both in the settled window; also visual limit-cycle inspection of B_t.
- **Starvation and fairness:** per-class completion ≥ 90% of native's; max queue wait ≤ drain cap; Jain index of per-class attainment (MIX-50, S6).
- **Drain-cap censoring:** cohorts in the last 30 s of the offered period are excluded from settled metrics when > 10% of their workflows hit the drain cap.

## 4. Hypotheses and decision rules (pre-registered)

The unit is the run. Seeds are paired across controllers (matched traces). Intervals are paired 95% bootstrap CIs over seeds (10,000 resamples), with t-based intervals reported alongside: with n = 3, a bootstrap has only 10 distinct resamples and is coarse. Every difference is reported in **absolute** terms (attainment points or wf/s). A retention or gain ratio is reported only when its denominator is ≥ 0.05 attainment.

| H | Primary contrast | "Supported" if | "Not supported" if |
|---|---|---|---|
| H1 | regret = O1 − C2 per stationary workload (B01) | some single-dimension workload has regret ≥ 0.10 attainment with CI excluding 0 | every workload has regret < 0.05, or CI includes 0 |
| H2 | stationary: regret(C3) vs regret(C2); dynamic: TL(C3) vs TL(C2) | C3 beats C2 with CI excluding 0 in ≥ half of the conditions where C2's regret or TL is ≥ 0.10 | otherwise; and if C2 never degrades, H2 is "not testable here" |
| H3 | Δ_tel = C5 − C4 and C3k − C3 (attainment), per condition | Δ_tel ≥ 0.05 with CI excluding 0 in ≥ 1 condition | — (redundancy is reported per condition as equivalence: CI within ±0.05) |
| H4 | across conditions: Δ_tel vs estimate error e = mean \|Σ f̂ − measured KV tokens\| / measured, vs T_rec(C4), vs a KV-bound indicator | Spearman ρ with \|ρ\| ≥ 0.5 for e and for the KV-bound indicator (descriptive; about 20–30 conditions) | \|ρ\| < 0.3 |
| H5 | C2 vs best adaptive on W0, R-0.6 and conditions with C2 regret < 0.05 | the difference's CI lies within ±0.05 (equivalence) | the CI excludes the margin |

- **Primary vs exploratory.** Primary contrasts are those in the table; everything else (C1b, C3 − C2, per-class results, oscillation) is exploratory and labeled as such. Holm correction is applied within each hypothesis family's primary contrasts.
- **Equal budgets vs serving pressure (descriptive, B01).** At the frozen C2 budget, per workload: in-flight workflows, decode sequences per step, ITL p90, KV peak, uncached prefill tokens per second. This directly answers "do equal token budgets imply comparable serving pressure?"

## 5. Integrity rules

1. **Data separation.** Calibration, development, oracle, confirmatory, dynamic and KV-bound data use disjoint seeds (`workload_definitions.md` §7). Pilot and development runs are never pooled with confirmatory runs.
2. **Freezing.** Controller parameters and manifests are frozen (sha256 in `configs/e1_5s/manifest_index.json`) before confirmatory data. Fixed baselines are never re-tuned on evaluation workloads. Adaptive parameters are tuned on W0 only.
3. **Matched traces.** Each seed is an identical arrival and shape trace across controllers (trace hash recorded).
4. **Telemetry validated before use** (G-T2, §7). A controller may use only signals that passed validation.
5. **Interference and thermal.** A run is flagged if mean SM clock < 0.9 × the block median, GPU temperature > 83 °C, or an external process appears. Flagged runs are kept and reported. A flagged confirmatory run is repeated once with the same seed, and both runs are reported.
6. **Preservation.** Failed runs, negative results and all raw data are kept. Deviations are logged in `docs/e1_5s/decisions.md`.
7. **Gates** depend on integrity criteria, never on positive findings.

## 6. Required instrumentation (B00-I, CPU only)

| # | Item | Notes |
|---|---|---|
| I1 | Phased open-loop generator | Phases {duration, arrival process (Poisson or on/off MMPP), rate, shape}; linear ramps by per-arrival interpolation and thinning; phase id written to `workflows.jsonl` only |
| I2 | Per-workflow shape | Document words, output caps, hidden output length, sharing group, independent flag. Today `out_tokens` and `doc_words` are run-global in `RunCfg` |
| I3 | Hidden output length transport (OUT-U) | The controller sees only the declared cap |
| I4 | Estimators f̂_app (declared, sharing-aware) and κ | — |
| I5 | Adaptive token-budget law; controllers C3, C3k, C4, C5; mode `black+engine`; oracles O1 and O2 | — |
| I6 | Client signals | Windowed TTFT p90, ITL p50 per request, error and 429 counters in `ClientStats` |
| I7 | `ServerView` extension | Prefix-cache hit-ratio rate over the window; preemption delta |
| I8 | Controller state logging | Per tick in `sched_trace.jsonl` |
| I9 | Analysis scripts | Cohort metrics, recovery and transient loss, oscillation, regret, condition map, figures; all pure post-processing |
| I10 | Manifest generator and segment runner | E1.5 pattern (`e15s_make_manifests.py`, sha freeze, resumable runner, per-block preflight) |
| I11 | Tests | Leakage (all four modes), no-future-information, identical-law equivalence, AIMD invariants, generator determinism (trace hashes), equal-volume rate computation |

**Estimated effort:** one working session of CPU work, plus a mock-server dry run of every manifest.

## 7. Telemetry validation (G-T2)

- **Prefix-cache counters:** compare per-run deltas of `prefix_cache_hits_total` / `queries_total` against Σ ledger `cached_tokens` / Σ `input_tokens`. **CPU-only on E1.5 raw data** (288 confirmatory runs already log both). Pass: per-run agreement within 2%.
- **KV usage gauge:** validated in E1.5 G-T against KV events. Here, check its responsiveness: the lag between a KV-event-derived usage step and the gauge at a 0.25 s poll, on B00 runs. Pass: lag ≤ 1 s, which is well below the 10 s control window.
- **Preemption counter:** cross-check against preemption evidence in KV events. Rare events are reported, not validated statistically.
- **Unusable:** `prompt_tokens_recomputed_total` (reads 0, E1 B08); it is excluded.
- **KV events** are used as **evidence only**, never as controller input, because they are not a standard client-facing metric.

## 8. Gate G-E1.5s-P1 decision rule for B02 scope (pre-registered)

- **Full or core B02** proceeds if some dimension shows C2 regret ≥ 0.10, or if C2 and C1 differ by ≥ 0.10 on any workload.
- **Otherwise** a fixed budget is robust in our setting. B02 shrinks to S1 and S7 as a robustness check, and B05 still runs (H3 needs it).
- **Literature:** the NeurIPS 2026 bottleneck-shift paper is read in full before P2 claims are framed.

## 9. Run count and GPU time

Per-run wall time is taken from E1.5 open-loop runs: **4.9 min** for 240 s offered plus drain and reset. Dynamic runs offer 420 s, estimated at **8 min**. Isolated runs take 1–5 min depending on output length.

| Block | Runs (full) | GPU-h (full) | Runs (lean) | GPU-h (lean) |
|---|---|---|---|---|
| B00 (G-T2 live, isolated × 12 shapes × 2, λ0 pilot 10, KVB check) | ≈ 40 | 2.5 | ≈ 32 | 2.0 |
| B01-cal (C1 6×2, C2 8×2, C1b 3×2) | 34 | 2.8 | 34 | 2.8 |
| B01-orc (15 workloads × 4 budgets × 1 seed; lean 10 workloads) | 60 | 5.0 | 40 | 3.3 |
| B01 (C0, C1, C1b, C2 × 16 workloads + O1 × 15, × 3 seeds; lean 11 workloads) | 237 | 19.8 | 162 | 13.5 |
| **P1 subtotal** | **≈ 371** | **≈ 30** | **≈ 268** | **≈ 22** |
| B03-tune (C3 2×2 × 2 seeds, C5 θ 2 × 2, W-dev 8) | 20 | 1.7 | 20 | 1.7 |
| B03 (4 adaptive × 16 × 3; lean 11) | 192 | 16.0 | 132 | 11.0 |
| B02/B04 core (5 schedules × 9 controllers × 3; lean 3 schedules) | 135 | 18.0 | 81 | 10.8 |
| B05 (KVB 9 × 3 + O1 selection 4, KV-S1 9 × 3, 2 restarts) | 58 | 6.5 | 58 | 6.5 |
| **P2 subtotal (core)** | **≈ 405** | **≈ 42** | **≈ 291** | **≈ 30** |
| B02 extension (S2, S5, S6, S9) | +108 | +14.4 | — | — |
| R (restore S-orig) | — | 0.1 | — | 0.1 |
| **Total** | **≈ 776 core (884 with extension)** | **≈ 72 core (87)** | **≈ 559** | **≈ 52** |

Wall-clock time is about 10% above GPU run time (restarts, preflight, commits):

| Plan | Wall clock |
|---|---|
| Lean | ≈ 2.4 days |
| Core | ≈ 3.3 days |
| Full | ≈ 4 days |

P1 alone takes 22–30 GPU-h, about 1–1.4 days, and must pass its gate before P2.

## 10. Measurement limitations

1. **Context ≤ 4,096 tokens.** Shifts to long contexts (16k+) are out of scope.
2. **Output lengths are synthetic.** Fixed-output mode makes lengths deterministic. OUT-U simulates unknown lengths with a hidden per-request length; real EOS variability is absent.
3. **Black-box is simulated** by blocking telemetry on the same server. There are no provider rate limits, so the 429/error signal will almost never fire. Results say nothing about managed services.
4. **Engine telemetry is coarse:**
   - the KV gauge is server-wide and polled at ≤ 4 Hz;
   - prefix-hit counters are server-wide and cumulative (rates are computed over windows);
   - preemptions are rare;
   - the recompute counter is unusable.

   "White-box" here means standard `/metrics`, not engine-internal scheduler state, so it is weaker than P-PAS-style in-engine control.
5. **One model, one GPU, synthetic documents, a 3-stage chain only.** n = 3 seeds per cell gives wide intervals.
6. **The load generator runs on the GPU host**, as in E1.5. Client CPU contention is possible; scheduler overhead is logged.
7. **Time series are not independent.** Cohort-level series are summarized per run; the run is the unit of replication.
8. **Oracles are diagnostic only.** O1 is selected on one pilot seed with a 4-point grid, so it is a *reference*, not a true optimum. Regret against it is a lower bound.
