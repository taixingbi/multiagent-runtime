# E1.6 Gate Report

## G-E1.6-P0: Planning (2026-12-07, CPU only)

**Status: APPROVED by the owner 2026-12-07 (T16-D08):** P1, the full B01–B04 core matrix (no trims), B05 conditional, plus an exploratory T4 pilot. The GPU is idle on S-orig, restored at the E1.5s close-out.

### Deliverables

| Item | Where |
|---|---|
| Research plan, RQs, hypotheses H1–H6 | `research_plan.md` |
| Proposed architecture: reuse table, topologies, records, derived metrics | `topology_design.md` |
| Experimental matrix, controls, decision rules, pilot, measurement limits, run and GPU estimate | `experimental_protocol.md` |
| Literature overlap | `literature_review.md` |
| Decisions | `decisions.md` (T16-D01–D07) |
| Code | `src/e16/prompts.py`, `src/e16/topology.py`, `scripts/e16_run.py`, `tests/test_e16.py` (17 tests, mock only) |

### Summary for the owner

- **Architecture.** E1's agents (MAFB v1 P/E/V), layouts, streaming client, tasks, evaluator and samplers are reused unchanged. One new module generalises the layouts to a workflow history and runs:
  - T1 sequential;
  - T2 fork-join (k branches; decompose or redundant; shared or partitioned context);
  - T3 fixed-n loops.

  Per-request and per-workflow records include the critical path, depth, in-flight count and token totals. Workflows run strictly one at a time, each on a cold cache.
- **Matrix (compact).**
  - B00 is validation plus a pilot: 17 short runs.
  - B01–B04 is 63 runs: matched comparison, fan-out k ∈ {2, 4, 8} at two work points, loop n ∈ {1, 2, 3} × layout {P0, P3}, and context sharing.
  - B05 (conditional) is 3 runs of 120 real tasks with quality.
  - T4 is excluded unless B01–B03 justify it.
- **Estimate.** Core ≈ 80 runs, ≈ 5.5–6 GPU-h. With B05, 83 runs, ≈ 7–7.5 GPU-h. B00-I CPU work ≈ 2 h.
- **Literature overlap.**
  - MAServeBench (Oct 2026) already defines fork-join and loop templates and measures them in *multi-session* serving with natural workflows.
  - Skeleton-of-Thought already shows batched parallel decoding cuts latency on one GPU.
  - E1.6's contribution is therefore **quantitative and modest**: a single-session isolation of structure from work, width and iteration sweeps, critical-path and Amdahl decomposition, layout-dependent loop reuse, and a natural-workflow and quality cross-check.
- **Expected results** (pre-registered predictions; any of them may fail):
  - parallel fan-out cuts latency to ≈ 0.4–0.5× at matched work, while GPU work per workflow barely changes;
  - loops are slower than a chain at matched work;
  - KV never binds in one session;
  - loop reuse depends on layout.
- **Measurement limits that matter.**
  - nvidia-smi utilization is a kernel-busy fraction, not occupancy.
  - The KV gauge is polled every 0.25 s.
  - Prefix reuse comes from client-side `cached_tokens`; the engine counters failed validation in E1.5s.
  - Quality has low power at n = 120.
  - max-model-len 4,096 bounds loop depth.

### Decisions needed from the owner

1. **Approve P1 (B00-I + B00):** about 2 h CPU, then about 45 min GPU on S-orig, with no restart. I would stop at G-E1.6-P1 with the pilot report and the frozen matrix, or continue into B01–B04 if you approve that too.
2. **Approve or trim the core matrix** (B01–B04, 63 runs, ≈ 5 GPU-h). Possible trims:
   - drop the D-light point (−12 runs);
   - drop P2 from B04 (−6 runs).
3. **B05 (natural regime, real tasks, quality):** approve now as conditional on G-E1.6-P2, or decide at that gate.

### Not done, by scope

- No GPU run.
- No change to E1, E1.5 or E1.5s results.
- No push, no E2, no Bedrock.

## G-E1.6-P1: Validation, pilot and freeze (2026-12-07)

**Gate: PASS → B01–B04, plus B05 (quality gate passed), frozen and started automatically per the owner's instruction (T16-D08).** Every check is in `results/e1_6/tables/b00.json`.

### Time and GPU

| Step | Elapsed (ET) | GPU |
|---|---|---|
| B00-I (CPU): T4, runner, preflight, manifests, metrics, quality protocol, gate and analysis scripts | 08:31–08:43 (12 min) | live tokenizer only (P6 length replay) |
| B00, 19 runs | 08:43:57–09:19:58 (36.0 min) | gpu-node-1, S-orig |
| X01, 6 runs (exploratory) | 09:20:29–09:38:18 (17.8 min) | gpu-node-1, S-orig |
| Analysis, freeze, report | 09:38–09:40 | none |

- **Runs:** 25 of 25 OK, with 0 failed workflows and 0 retries.
- **P1 total:** ≈ 54 GPU-min, ≈ 1 h 15 min wall from approval.

### Validation (all PASS)

| Check | Result |
|---|---|
| V-graph: calls and depth match each topology | all workflows |
| V-fixed: exact output lengths | all fixed-length requests |
| V-cold: planner `cached_tokens` = 0 after each reset | all workflows |
| V-errors | 0 request errors |
| V-concur: intra-session concurrency | peak in-flight = k in 100% of T2 workflows; median branch start spread ≤ 7 ms |
| V-cadence | GPU sampler 0.100 s; /metrics poll 0.257 s |
| V-overhead: samplers on/off | 1.0006 |
| V-cache | P3 loops: 100% of requests reuse ≥ 0.9 × the previous prompt. T2 shared branches: 100% reuse ≥ 0.8 × the planner prompt |
| V-cost: per-request model e2e = a + b · uncached + c · output, on 260 isolated requests | a = 35 ms, b = 0.180 ms/token, c = 20.1 ms/token, R² = 0.99996 |

### Frozen by the pre-registered rules (`tables/freeze.json`)

- **E_heavy = 1,024:** T1 at D-heavy took 25.0 s, under the 40 s limit.
- **E_loop = 256:** both worst-case loop runs succeeded.
- **k = 8 kept:** 0 failures; KV gauge peak 0.041.
- **B05 frozen:** quality gate passed. Each natural pilot topology had extractable answers 1.00 and verifier JSON 1.00.
- **Cost model:** frozen.
- **Amendments before data:** D-heavy and D-light documents use 800 words (T16-D11).

### Pilot observations (seed 901, 10 workflows; not confirmatory, never pooled)

| D-heavy, wall / T1 | T2k2 | T2k4 | T2k8 | T3n2 | T3n3 |
|---|---|---|---|---|---|
| ratio | 0.593 | 0.392 | 0.291 | 1.005 | 1.012 |
| effective decode batch | 1.73 | 2.72 | 3.85 | 1.00 | 1.00 |
| cached fraction (T1 0.61) | 0.63 | 0.74 | 0.83 | 0.78 | 0.83 |
| energy per workflow (T1 7.7 kJ) | — | 2.9 kJ | 2.2 kJ | — | 7.8 kJ |

- **D-light:** T2k4 / T1 = 0.603.
- **Prediction status** (for the confirmatory blocks to test):
  - pilot H1 is inside its predicted range;
  - H2(a) ≈ 0.21;
  - H2(b) ≈ 0.50, on the rule's boundary;
  - **H3 is unlikely to reach its 1.05 threshold.** Loops cost only ≈ 0.5–1.2% at matched output, because P3 makes their extra input almost entirely cached.
- **Correction to P0's narrative** (`research_plan.md` H4 prose; not its decision rule):
  - fan-out does **not** "buy latency, not efficiency" in a single session;
  - GPU-busy seconds and energy per workflow fall almost in proportion to wall time, because power stays ≈ 305 W while k branches decode per step;
  - energy per workflow is now a descriptive metric (T16-D13).
- **Natural pilot** (10 real tasks):
  - T2k4 redundant is 1.12× T1, because it generates 2× the output tokens;
  - T3n2 is 1.62× T1;
  - accuracy: T1 8/10, T2r 7/10, T3n2 6/10. That is too few tasks for any inference.
- **Partitioned branches** (V, 3 workflows) were slower than shared (10.3 vs 9.8 s), despite 30% fewer input tokens. Their cached fraction drops 0.74 → 0.26, so uncached prefill doubles.

### X01: exploratory T4 hybrid (seed 902, 10 workflows; `tables/x01.json`)

| Run | wall / T1 | calls | depth | cached frac | eff. batch |
|---|---|---|---|---|---|
| T2k4 | 0.391 | 6 | 3 | 0.74 | 2.72 |
| T3n2 | 1.005 | 5 | 5 | 0.78 | 1.00 |
| T4k2n2 | 0.601 | 7 | 5 | 0.79 | 1.73 |
| T4k4n2 | 0.400 | 11 | 5 | 0.86 | 2.72 |
| T4k2n2, P0 | 0.618 | 7 | 5 | 0.53 | 1.73 |

- **The hybrid composes almost multiplicatively:** (T2kK / T1) × (T3n2 / T1) predicts T4k4n2 at 0.393 against 0.400 observed, and T4k2n2 at 0.596 against 0.601 (k = 2 uses a cross-seed ratio).
- At matched output, a verify/revise loop around a fan-out costs ≈ 1–2% more than the fan-out alone.
- Under P0, T4 loses cache reuse (0.53 vs 0.79) and is 2.8% slower.
- One seed only; exploratory.

### Limitations confirmed in the pilot

- **nvidia-smi utilization reads 91–99% for every topology**, so it does not discriminate between them. Effective decode batch, GPU-busy seconds and energy are reported instead.
- **The KV gauge stays ≈ 0.04 for k = 1–8**, because total output is matched and branches share the document prefix. The ledger upper bound, which ignores sharing, rises to 0.20 at k = 8. H4's KV threshold (0.5) is far from binding in one session.

### Next (automatic, within approved scope)

B01 → B02 → B03 → B04 → B05 in one segment, on S-orig with no restart: 66 runs, est. ≈ 6.5 h, ending ≈ 16:30 ET. Then the analysis, a report per block, the S-orig check and the final report.


## Block reports B01–B05 and the final gate (2026-12-07)

The full analysis is in `final_report.md`. The numbers are in `results/e1_6/tables/main.json`, `main_B0x.json` and `b05.json`.

**Common to every block:**
- GPU: gpu-node-1 only, S-orig, no restart.
- Preflight P1–P6 passed before each block (commits `E1.6 (topology): preflight PASS (S-orig) before B0x`).
- GPU use is exclusive wall time. Board energy is integrated power.

| Block | Elapsed (ET) | GPU | Runs | Workflows |
|---|---|---|---|---|
| B01 | 09:40:35–11:25:44 (1.75 h) | 0.54 kWh, nvidia-smi util 95% | 15/15 | 300/300 |
| B02 | 11:26:23–12:05:55 (0.66 h) | 0.19 kWh, util 87% | 15/15 | 300/300 |
| B03 | 12:06:39–13:49:45 (1.72 h) | 0.53 kWh, util 94% | 18/18 | 360/360 |
| B04 | 13:50:23–15:16:40 (1.44 h) | 0.44 kWh, util 94% | 15/15 | 300/300 |
| B05 | 15:17:17–16:16:30 (0.99 h) | 0.22 kWh, util 87% | 3/3, one retried | 360/360 kept |

### B01: matched work, D-heavy

**Findings:**
- **Fan-out:** T2k2 0.592, T2k4 0.391 [0.389, 0.393] of T1 wall time; **H1 supported**.
- **Loops:** T3n2 1.006, T3n3 1.012. The CI excludes 1 but the effect is far below the 1.05 threshold, so **H3 is inconclusive by rule; the predicted magnitude is not met**.
- **Demand ratios** are 1.004–1.010, so the effects are structural.
- **Effective decode batch:** 1.73 (k = 2) and 2.72 (k = 4).
- **Energy per workflow:** 7.7 kJ (T1), 4.5 kJ (k = 2), 3.0 kJ (k = 4).

**Limitations:** synthetic fixed-length outputs; n = 3 seeds.

### B02: fan-out scaling

**Findings:**
- **Heavy, k = 8:** 0.291.
- **Light, k = 2/4/8:** 0.734 / 0.604 / 0.540.
- **H2 supported:** (a) = 0.213; (b) = 0.497, just under its 0.5 threshold, so the diminishing-returns claim is marginal.
- **Light gains less** because the serial P and V steps are a larger share of the work (an Amdahl limit). Its effective batch reaches only 2.0 at k = 8.

**Limitations:** the k = 8 KV ledger bound reaches 0.20, but the gauge stays ≤ 0.04.

### B03: loops with unmatched work, P0 vs P3

**Findings:**
- **Wall time vs T1:** T3n2u 1.68–1.70×, T3n3u 2.35–2.41×.
- **Structure ratios** are 1.000–1.004, so loop cost is entirely the added tokens.
- **Cached fraction, P3 − P0:** +0.400 (n = 2) and +0.298 (n = 3); **H5 supported** (p_Holm < 1e-4).
- **Wall-time value of P3:** only 1.8–2.7%.

**Limitations:** 600-word documents (the length cap); loop depth is limited to 3 by max-model-len.

### B04: context and layout, D-heavy

**Findings:**
- **Partition / shared:** 1.056 [1.054, 1.057].
- **Layout P0 / P3:** 1.047 (T2k4) and 1.022 (T3n2).
- **Layout P2 / P3:** 0.999 and 1.001.
- **H6 supported** on the ±0.10 equivalence margin. Both costs are real but small.
- **Why partition is slower:** it lowers input but loses prefix sharing (cached fraction 0.26 vs 0.74; uncached tokens 2.42× vs 1.22× of T1). It is therefore slower and uses 6.6% more energy.

**Limitations:** the effects depend on the prefill share, which is small at these lengths.

### B05: natural regime, 120 real tasks, seed 911

**Findings:**
- **Quality gate PASS:** extractable 100%; verifier parsed 100%.
- **T1:** 73.3% accuracy, 5.16 s median.
- **T2k4r:** 75.0%, 1.095× wall at 2.05× demand. McNemar 6/4, p = 0.75.
- **T3n2:** 70.0%, 1.572× wall at 1.56× demand. McNemar 4/8, p = 0.39.
- No detectable quality difference.

**Failed attempt:**
- The first T2k4r attempt failed: one request got a connection reset from the node-local server, with no server-side error logged.
- It was retried once under the runner rule and succeeded. The failed attempt is kept in `raw/_failed/` and is not analysed.

**Limitations:** one seed; n = 120 cannot detect differences below about 10 points.

### Final gate

- **Matrix:** all approved blocks complete: 63/63 confirmatory runs, no trims, no repeats beyond the one rule-based retry in B05.
- **Hypotheses:**

| H1 | H2 | H3 | H4 | H5 | H6 |
|---|---|---|---|---|---|
| supported | supported, (b) marginal | inconclusive (magnitude not met) | supported | supported | supported |

- **Serving:** final preflight with S-orig PASS (`results/e1_6/preflight/2026-12-07T211809+0000.json`). Serving never changed, so no restore was needed.
- **Still not done, by scope:** no push, no E2, no Bedrock.
