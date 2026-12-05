# E1.5 Final Report: KV-Capacity Cliffs, Retention and Admission for Sequential Multi-Agent Workflows

Platform 3, single GPU (gpu-node-1, Qwen2.5-7B-Instruct, vLLM 0.17.1, APC on). Executed 2026-12-04 18:10 ET – 2026-12-05 11:50 ET under `approvals/execution/e1_5_authorization.md`. Protocol: `docs/e1_5/protocol.md`. Decisions: `docs/e1_5/decisions.md` (E15-D01 … D28). Every finding carries an evidence tier: **M** measured, **D** derived from M by a stated formula, **I** inferred.

## Summary

| Question | Answer | Tier | Evidence |
|---|---|---|---|
| Is the capacity cliff reproducible? | Yes. WL-A throughput is flat at ≈ 0.85 wf/s up to c = 20 and falls to 0.41 at c ≥ 24, identically across 3 seeds | M | fig01; B01_confirm |
| Is it caused by KV capacity (H1)? | **Supported.** Pre-registered onset predictions c* = pool / footprint hold within ±8% across 4 pool sizes and 2 footprints | D | fig02; E15-D17 |
| Is the loss prefix recompute after eviction (H1a)? | **Supported.** At c = 24, 447k tokens are re-stored after eviction against ≈ 446k lost cached tokens; preemptions are ≈ 20 per run | D | §2 |
| Does a synchronized wave amplify it (H1b)? | **Not supported.** Single-wave and sustained runs agree within 10% at c = 32 | M | §1 |
| Does dependency delay cut retention (H2)? | **Rejected as stated.** 0 of 2,808 parent prefixes evicted across 0–10 s delays at every pressure | D | fig03; E15-D20 |
| Does workflow information predict eviction (H2a)? | **Supported.** Leave-one-run-out AUC 0.761 → 0.919 (+0.158; threshold 0.05) | D | §3 |
| Does a workflow-aware admission controller beat the best baseline (H3)? | **No.** It is below the best tuned baseline on goodput for both workloads. The frozen OR-criterion passes on WL-M only through short-class p95, while goodput drops | M/D | fig04; E15-D26 |
| How much of the gain survives without telemetry (H4)? | **Partly supported.** Without telemetry, the app-aware policy keeps 100% of its WL-A gain over native, but a pure black-box token budget also keeps 98%. Telemetry added nothing to these controllers, so "black-box retains less" is not supported | M/D | §6; E15-D27 |

**Main take-away.** The KV cliff is real, predictable from first principles (pool size / per-workflow footprint), and caused by the recompute of evicted parent prefixes. But under a latency SLO, the binding constraint is decode contention, which arrives *before* the KV cliff. An admission controller that budgets precisely up to KV capacity, as the workflow-aware policy does (and MARS/Basin-style controllers do), therefore loses to simpler controls that hold concurrency below the cliff (a fixed limit, or AIMD on TTFT).

## 1. Capacity-cliff characterization (B01)

- **Telemetry validated first (G-T, `docs/e1_5/telemetry_validation.md`).**
  - With the observability flags on, throughput changes by −0.3% to −1.4% and TTFT p50 by +0.2% to +1.3%.
  - Cached-token sums are identical at c = 16.
  - KV events had 0 sequence gaps in every run (E15-D12, D13).
- **Sustained closed-loop sweeps** (3 seeds × 5 points per workload, plus single waves; 51 runs; 13,266 requests; 0 failed). Onsets:
  - WL-A: c* = 21 (bracket 20–22);
  - WL-B (50% shared documents): c* 28 by the eviction rule, 34 by the throughput rule;
  - WL-C (1,200-word documents): c* = 38.
- **Above the onset:**
  - cached fraction falls from 0.624 to 0.02;
  - TTFT p50 rises 11× (296 ms → 3.3 s at c = 20 → 24);
  - decode throughput halves (165 → 79 tok/s) as recompute prefill takes over the batch.
- **H1b (synchronized waves) not supported.** E1's single-wave design gives makespan throughput 0.46 (c = 24) and 0.41 (c = 32). Sustained runs give 0.41 at c = 24 and 28. Waves do not make the cliff worse.

## 2. Root cause (B02, H1 and H1a)

- **Intervention.** KV capacity was changed by restarting the server (0.5×, 0.75×, ≈1.6× pool), and per-workflow footprint was changed through document length (600 words) and output length (256 tokens).
- **Predictions registered before any B02 data (E15-D15):**
  - footprint F ≈ 3,550 tokens per WL-A workflow, so c* = pool / F;
  - all onsets within ±25% of prediction;
  - onsets monotone in pool size.

| Arm | Pool (blocks) | Predicted c* | Measured (throughput / eviction rule) | Error |
|---|---|---|---|---|
| 0.5× | 2,331 | 10.5 | 11 / 11 | +5% |
| 0.75× | 3,496 | 16 | 17 / 15 | ±6% |
| 1.0× | 4,662 | 21 | 21 / 21 | 0% |
| ≈1.6× | 7,420 | 34 | 34 / 34 | 0% |
| 600-word docs | 4,662 | 65 | 60 / 60 | −8% |
| WL-C, 256 output tokens | 4,662 | below 38 | 34 / 30 | as predicted |

- **Onset rule disclosure.** E15-D15 did not define "onset" operationally. Two rules were written after the data, and both are reported (E15-D17); neither changes the verdict.
- **H1a (tier D).**
  - The direct recompute measure (E15-D09: a block hash stored, removed, then stored again) at WL-A c = 24 counts **447,509 re-stored tokens per run**.
  - Lost cached tokens are ≈ 446k (reuse bound ≈ 0.624 × 742k input, minus 16.8k cached).
  - Preemptions are about 20 per run, and the eviction join counts 432 of 432 dependent prefixes evicted before reuse.
  - So the lost throughput is almost entirely recomputation of finished parents' evicted prefixes, not preemption of running requests. The causal attribution is tier I.

## 3. Cache retention and the value of dependency information (B03, H2 and H2a)

- **H2 rejected as stated.** B03 varied the delay between a parent's end and its child's submission over {0, 0.5, 1, 2, 5, 10} s, at c = 8 / 16 / 20 (peak KV 0.38 / 0.76 / 0.95), 3 seeds each (72 runs).
  - Parent-prefix survival is **1.000 in every cell** (0 of 2,808 evicted), and cached fraction is constant at 0.624.
  - Delay lowers throughput only because slots wait (fig03).
  - **Tier I explanation:** a waiting workflow holds its slot and adds no demand. Eviction needs *other* admissions to fill the pool, which is the H1 mechanism.
  - **Limitation:** the closed loop cannot test arrivals that continue during a gap. That case is covered only indirectly by the open-loop B05/B06 runs.
- **H2a supported (`results/e1_5/tables/h2a.json`).**
  - Data: 8,172 dependent requests (4,644 evicted) from the 35 confirmatory runs that contain evictions.
  - A request-level logistic model (input tokens, in-flight requests, concurrency, time in run) reaches leave-one-run-out AUC **0.761**. Adding workflow features (stage, parent age, shared-prefix length, gap) raises it to **0.919**.
  - Single-feature gains: parent age +0.061, stage +0.040, shared-prefix length +0.040, gap −0.000, which is consistent with H2.
- **WL-I (matched independent requests).** WL-I reaches roughly half of WL-A's throughput: 0.41 vs 0.85 wf/s at c = 16–20, with cached fraction 0.02 vs 0.62. Dependency reuse is worth about 2× capacity at these loads (tier M).

## 4. Resource isolation (B04)

- **Isolated latency (c = 1):** median workflow latency is 4.76 s for the long class and 4.11 s for the short class. The SLOs (4 × isolated) are 19.0 s and 16.5 s.
- **Short class loses its advantage when mixed (WL-M).** Short p50 ≈ long p50: 16.4 vs 16.5 s at c = 16 with 25% short, and 23.2 vs 23.3 s at c = 24. Short-class SLO attainment falls to 0% at c = 24 with 25–50% short.
- **No KV involvement.** No B04 run has an eviction or a preemption, so the interference is decode batching, not KV (tier M facts, tier I mechanism). This interference is generic to continuous batching; it is not specific to multi-agent workloads.

## 5. Scheduler baselines and the workflow-aware controller (B05, H3)

- **Setup.**
  - Open loop with Poisson arrivals for 240 s and a 120 s drain cap. Each seed is a matched trace across policies.
  - λ is chosen by a native-only pilot (E15-D23): WL-A 0.8 wf/s and WL-M (50% short) 1.4 wf/s. Both rates collapse native admission.
  - Every tunable policy gets the same 2-value grid, frozen at G-E1.5A, on pilot seeds (E15-D24).
  - Confirmatory: 6 policies × 2 workloads × 3 seeds = 36 runs, policy order rotated per seed, 0 failed.
- **The workflow-aware policy** (`src/e15/policies.py`):
  - a workflow-footprint budget against a history-known pool (from H1);
  - no delay term (H2 rejected);
  - short-first ordering with backfill, and aging;
  - in white mode only, a KV safety valve.
  - It is a re-implementation of a known idea (MARS external admission, Basin predicted-peak reservation), not a new mechanism (E15-D05).

| Policy (tuned) | WL-A goodput (wf/s, mean of 3) | WL-M goodput | WL-M short p95 (s) |
|---|---|---|---|
| native | 0.188 | 0.026 | 227.5 |
| fixed L = 16 | 0.415 | **0.136** | 70.1 |
| token budget 0.85 × pool | 0.365 | 0.046 | 49.0 |
| KV threshold 0.80 | 0.308 | 0.031 | 183.4 |
| AIMD, TTFT target 2 s | **0.432** | 0.106 | 68.7 |
| workflow_aware η = 0.85 | 0.364 | 0.040 | **46.4** |

- **Paired comparisons** against the best baseline by pilot goodput (fixed L = 16 on both workloads; bootstrap 95% CI over seeds):

| Workload | Goodput difference | Wins | Short-class p95 change | Verdict |
|---|---|---|---|---|
| WL-A | −0.051 [−0.079, −0.017] | 0/3 | — | not accepted |
| WL-M | −0.096 [−0.163, −0.062] | 0/3 | −37.2% [−51.4%, −22.2%] | frozen OR-rule met via the p95 branch, with no class starved |

  - **WL-M verdict, plainly:** the frozen criterion is met, but this is not a practical improvement. Goodput falls, and the p95 gain equals that of a plain token budget (−8.2% [−18.5%, +0.2%] vs token budget). The gain therefore comes from footprint budgeting, not from workflow-specific information. The weakness of the OR criterion is disclosed (E15-D26).
  - **Against native:** +0.176 [0.058, 0.246] on WL-A, 3 of 3 seeds. Any reasonable admission control rescues the overloaded native server.
- **Why the KV-edge budget loses (tier I, supported by B04 and the pilots).**
  - Under a latency SLO, per-token decode time grows with in-flight work long before the KV pool fills.
  - The footprint budget admits about 20 WL-A workflows (pool / 3,643), right at the cliff edge. The fixed limit (16) and AIMD (which reacts to TTFT) hold concurrency lower.
  - On WL-M the short footprint is small, so the budget admits many workflows and inflates decode batches. Its aging (20 s) is shorter than the queueing delay under overload, so short-first ordering degrades to FIFO.

## 6. Observability (B06, H4) and ablations

- **Setup.** 24 runs (0 failed) on the B05_confirm seeds, paired with the white-mode and native runs from B05_confirm (`scripts/e15_b06.py`, `results/e1_5/tables/b06.json`).
  - **App mode** (`workflow_aware-app`): the workflow-aware policy without server telemetry, so without the KV safety valve. Its footprints come from the history profile.
  - **Black mode** (`token_budget-black`): a token budget that sees only responses. `GuardedClient` blocks every server metric, and footprints are learned from returned token counts.
  - **Ablations:** workflow_aware without short-class priority (`-noprio`) and without aging (`-noage`), both in white mode.
- **Retention** is (variant − native) / (white reference − native) on seed-mean goodput. H4 requires ≥ 70% for the app-aware policy, and less for pure black-box.

| Workload | Variant | Goodput (wf/s) | White reference | Retention of gain over native |
|---|---|---|---|---|
| WL-A | workflow_aware, app mode | 0.364 | 0.364 | **1.00** (identical on all 3 seeds) |
| WL-A | token budget, black mode | 0.361 | 0.365 | **0.98** (diff −0.004 [−0.008, 0.000]) |
| WL-M | workflow_aware, app mode | 0.042 | 0.040 | ill-conditioned (gain over native only +0.014; per seed 2.0 / −1.0 / 0.8) |
| WL-M | token budget, black mode | 0.044 | 0.046 | ill-conditioned (diff −0.001 [−0.004, 0.004]) |

- **H4 partly supported (tier D).**
  - The app-aware policy keeps all of its gain on WL-A.
  - The prediction that pure black-box keeps *less* fails: the black-box token budget keeps 98%.
  - On WL-M every variant is within 0.002 wf/s of its reference, with CIs spanning 0.
  - **Tier I reading:** telemetry was never what these controllers relied on. At η = 0.85 the white-mode KV valve (kv_hi = 0.95) never changed a decision; app and white runs are identical on WL-A. Footprints learned from responses are as good as server-side KV numbers. This agrees with §5: the binding constraint is decode contention, which neither KV signal measures.
- **Ablations (vs white workflow_aware, paired over 3 seeds).**

| Workload | Ablation | Goodput difference | Short-class p95 change |
|---|---|---|---|
| WL-A | no class priority | +0.001 [−0.004, 0.008] | — |
| WL-A | no aging | −0.001 [−0.008, 0.008] | — |
| WL-M | no class priority | +0.006 [0.000, 0.017] | +2.1% [+0.3%, +3.4%] |
| WL-M | no aging | +0.007 [0.000, 0.017] | **−36.9% [−69.1%, −2.5%]** |

  - Neither component adds goodput.
  - Short-first priority is worth only about 2% of short p95.
  - Aging is harmful under this overload. Queueing delay exceeds age_s = 20 s, so aging promotes long workflows ahead of short ones (the FIFO degradation in E15-D24). Removing it is the only variant that improves anything, and only short p95.
  - Every class completes 100% in every variant, so no class is starved.
- **Limitation.** The black mode here is simulated by blocking telemetry in the client. It says nothing about any managed service (protocol §9).

## 7. Statistics

- **Unit and intervals.** The run is the unit of replication; there are ≥ 3 independent runs per confirmatory condition. Intervals are 95% percentile bootstrap CIs over runs or seeds (10,000 resamples). Policy comparisons use paired seeds with the sign count reported; with n = 3 the exact sign test cannot reach p < 0.05, so it is descriptive only.
- **Data separation.** Pilot, diagnostic and mock data are never pooled with confirmatory data.
- **Variance.** Seed-to-seed variance in open-loop goodput is large (for example AIMD on WL-A: 0.21–0.59), and three seeds give wide intervals. Claims rest on paired differences, not on means.

## 8. Negative results and limitations

- **Hypothesis outcomes.**
  - H2 rejected as stated.
  - H1b not supported.
  - H3 not supported in practice. The WL-M technical pass is disclosed.
  - H4 only partly supported: pure black-box retains as much as app-aware, because telemetry was not what the controllers relied on.
  - The aging component of the workflow-aware policy is harmful under overload (B06 ablation).
- **Model and system scope.** One model, one GPU, one vLLM version, synthetic documents. The prompts are the MAFB v1 templates, and every stage has a fixed 64-token output except where B02 varies it.
- **Closed-loop delay test.** The B03 closed-loop design cannot separate dependency delay from load when arrivals continue during gaps.
- **Rules and criteria written or exposed after data.**
  - The onset rules were written after the B02 data (both reported).
  - The B05 OR acceptance criterion permits a goodput regression; this was found only when it was applied.
- **Procedural deviations (disclosed).**
  - The workflow-aware policy was committed before B04 was analysed (E15-D22).
  - Resource-config path fixes followed the repository and platform renames (E15-D16, D25).
- **Black-box claims.** Results from simulated black-box modes are not claims about any managed service (protocol §9).

## 9. Updated novelty assessment

- **Not novel (prior art):** that KV exhaustion collapses throughput, and admission control on KV and footprint (Basin, MARS, WAIT, InferCept, Continuum; `literature_review.md` §6).
- **E1.5's contributions are empirical:**
  1. A **causal, pre-registered** test that the multi-agent cliff onset follows pool / per-workflow footprint, across 4 capacities and 2 footprints, with direct per-block eviction evidence (KV events joined to the request ledger).
  2. Evidence that the lost work is **recompute of finished parents' prefixes**, not preemption.
  3. A negative result: **dependency delay alone does not reduce prefix survival.** Concurrent footprint does, and workflow state (stage, parent age) predicts eviction far better than request features.
  4. A negative result for **KV-edge admission under latency SLOs**: decode contention binds first, so simple concurrency or TTFT controls beat a footprint-to-capacity controller on goodput.

## 10. Reproducibility

- **Frozen inputs.** Every confirmatory manifest is frozen with a sha256 in `configs/e1_5/manifest_index.json`, generated deterministically by `scripts/e15_make_manifests.py`. Seeds are unique per run, except intentionally matched open-loop traces.
- **Raw data:** `results/e1_5/raw/{pilot,confirm,diag}/<run>/` (request ledger, tokens, KV events, metrics, GPU samples, meta). Tracking files: `results/e1_5/block_tracking.jsonl` and `run_index.jsonl`.
- **Analysis, all pure post-processing:**
  - `scripts/e15_analyze.py`: per-run summaries;
  - `scripts/e15_b02_onsets.py`: onsets;
  - `scripts/e15_h2a.py`: the H2a predictor;
  - `scripts/e15_openloop.py`: goodput and paired comparisons;
  - `scripts/e15_b06.py`: H4 retention and ablations;
  - `scripts/e15_figures.py`: figures and their CSV tables.
- **Serving modes:** `src/e15/serving.py`. Runner: `scripts/e15_run_block.py`. Orchestrator: `scripts/e15_segment.sh`.

## 11. Gate G-E1.5

**Verdict: PASS (2026-12-05 11:50 ET).** Hypothesis outcomes are reported as results, negative ones included (protocol §11); they do not decide the gate.

| Criterion | Status | Evidence |
|---|---|---|
| Every frozen block complete | **Yes.** B00–B06, R and B07 done. 353 runs: 288 confirmatory, 49 pilot, 16 diagnostic; 0 failed, 0 retries after the B01 resume | `progress.md`, `run_index.jsonl`, `block_tracking.jsonl` |
| Telemetry validated before use | **Yes.** G-T: observability overhead ≤ 1.4% on throughput; 0 KV-event sequence gaps in every run | `telemetry_validation.md`, E15-D12/D13 |
| Every confirmatory manifest frozen before its data | **Yes**, with sha256. Post-data rules (onset definitions) and the weak OR criterion are disclosed | `configs/e1_5/manifest_index.json`, §8 |
| E1 read-only | **Yes.** No file under `results/e1/` or `docs/e1_*.md` changed since the first E1.5 commit (`9ed29bf`). Shared files changed: `pyproject.toml`/`uv.lock` (analysis dependencies), `.gitignore`, `README.md`, and the occupancy-marker path (E15-D16, D25) | `git diff 9ed29bf~1 HEAD` |
| Single GPU, scope respected | **Yes.** gpu-node-1 only; no gpu-node-2, AWS or Bedrock; no vLLM source, driver, OS or network change; no E2 work; nothing pushed | preflight P3 in every block |
| Original serving restored | **Yes.** Original command relaunched 11:39 ET; preflight S-orig PASS P1–P6, args_match true; GPU released | E15-D28, `results/e1_5/preflight/R_restore_S-orig.json` |
| Tests pass, tree clean | **Yes.** 31 passed (restore preflight P5) | — |
| Progress, timing and decisions complete | **Yes.** Per-block start/end, ETA vs actual, GPU minutes; decisions E15-D01 … D28 | `progress.md`, `decisions.md` |

- **Totals.** Clock time 2026-12-04 18:10 → 2026-12-05 11:50 ET: 17 h 40 min. GPU run time: 14.9 h (sum of run wall times).
- **Deviations:** listed in §8. None changes a verdict.
- **Not done (outside the authorization):** no push, no E2 design or runs. Whether to proceed to E2 is the owner's decision.
