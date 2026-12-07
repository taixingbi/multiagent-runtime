# Platform 3 Research Summary: E1, E1.5, E1.5s, E1.6

Research review, 2026-12-07 (CPU only; no new GPU runs). The source of truth for every number is the experiment's own report, cited per section. This document only collects them.

- Repository state reviewed: `013f4cc`, the same on local main and origin/main.
- New derived tables are in `results/review/`. They come from `scripts/review_e16_extras.py` and `scripts/review_cross.py`, are post hoc and exploratory, and change no verdict.

**Evidence classes used throughout:**
- **C (confirmatory):** frozen manifest and decision rule set before the data, with n ≥ 3 seeds.
- **X (exploratory):** collected under a frozen manifest but not part of a pre-registered contrast. This includes post-hoc analyses.
- **P (pilot):** used to set parameters; never pooled with confirmatory data.

## Common setup (all four experiments)

| Item | Value |
|---|---|
| Hardware | gpu-node-1: one RTX 3090, 24 GB |
| Serving | vLLM 0.17.1, Qwen2.5-7B-Instruct fp16, max-model-len 4,096, gpu-memory-utilization 0.80. KV pool 74,592 tokens (4,662 blocks). Chunked prefill. APC on unless stated |
| Agents | MultiAgentFailBench v1 Planner → Executor → Verifier templates, vendored and unchanged (`src/e1/vendor/mafb_v1/`) |
| Tasks | Synthetic documents with fixed-length outputs for performance runs; 60 GSM8K + 60 HotpotQA for quality |
| Client | Runs node-local against localhost (E-D11), so there is no network hop |
| Unit of replication | The run. Requests inside a run share a cache and are not independent |

Every experiment shares one model, one GPU, one engine version and one context limit. No finding below has been tested outside that envelope.

---

## E1: Single-GPU multi-agent resource sharing and KV-cache characterization

**Status:** complete, G-E1 PASS (2026-12-04). **Report:** `docs/e1_final_report.md`, `docs/e1_statistical_report.md`.

**Research questions.** Where do multi-agent workflows waste work on one GPU, and is the KV cache the bottleneck?

**Configuration:**
- **Workloads:** W1 single agent; W2 chain; W3 fan-out; W4 independent chains; W5 chains with shared documents; W6 candidates.
- **Prompt layouts:** P0 role-first, P1 shared-first, P2 sections, P3 append-only transcript.
- **Cache:** APC on or off.
- **Runs:** 122 manifest runs, 10,434 requests, 0 failed, 3 runs per performance condition.

**Findings (C unless marked):**

| Finding | Number |
|---|---|
| Below capacity, APC captures all reuse that exists | Server reuse equals the token-level bound and an OPT replay (B08) |
| Reuse is set by prompt layout, not by the cache | P0 about 205 tokens per request (6–29%); P1, P2, P3: 0.58, 0.59, 0.65 |
| Caching saves prefill; decode dominates | Decode is 76–88% of request time. APC saves 2.9% of workflow time under P0, 12.7–16.1% with a shared-first layout. TTFT falls 2.8–4.6× |
| Layout costs no detectable accuracy | P3 − P0 = +6.7 points, p = 0.20, n = 120. Underpowered; would need about 430 tasks |
| Concurrency is compute-bound until the pool fills | 5.4× throughput at 16 workflows; no eviction |
| Capacity cliff | 16 → 24 long-document workflows: throughput −45%, median latency 3.2×, reuse 0.62 → 0.17 |
| No size isolation | Short workflows inherit long workflows' tail latency (p95 TTFT 4.1 vs 4.8 s) |

**Unexpected findings:**
- vLLM's own counters missed the eviction loss completely: no `kv_block_*` histograms, and the recompute counter reads 0.
- Under P0 the shared documents are never reused.

**Negative results:**
- APC does not help the original layout in any practical sense (−2.9%).
- No accuracy effect was detected for any layout.

**Limitations:**
- One day, one server instance per cache mode; APC on/off comparisons span a restart.
- Fixed 64-token outputs.
- Eviction is inferred, not observed.
- Quality n = 120.

**Practical implications:**
- Put shared context first (or use an append-only transcript) before buying any caching machinery.
- On a single 7B/24 GB setup, decode is the cost to attack.

## E1.5: KV-capacity cliff, retention, admission control and observability

**Status:** complete, G-E1.5 PASS (2026-12-05). **Report:** `docs/e1_5/final_report.md`.

**Research questions:**
- RQ1: is the cliff reproducible, and is it KV-caused?
- RQ2: does dependency delay drive eviction?
- RQ3: does a workflow-aware admission controller beat tuned baselines?
- RQ4: how much of its gain survives without telemetry?

**Configuration.**
- 353 runs: 288 confirmatory, 49 pilot, 16 diagnostic; 0 failed.
- KV events joined to the request ledger.
- KV capacity varied by restart (0.5×, 0.75×, 1×, ≈1.6× pool).
- Open-loop Poisson runs for the controllers: 6 policies × 2 workloads × 3 seeds.

**Hypotheses:**

| H | Verdict | Key number |
|---|---|---|
| H1: the cliff is caused by KV capacity | **supported** (C) | Onset c* = pool / footprint within ±8% across 4 pools and 2 footprints, predicted before the data |
| H1a: the loss is prefix recompute after eviction | **supported** (tier D) | 447,509 re-stored tokens per run vs ≈ 446k lost cached tokens; about 20 preemptions |
| H1b: synchronized waves amplify the cliff | **not supported** | Waves and sustained load agree within 10% |
| H2: dependency delay reduces prefix survival | **rejected as stated** | 0 of 2,808 parent prefixes evicted across 0–10 s delays |
| H2a: workflow features predict eviction | **supported** | LORO AUC 0.761 → 0.919 |
| H3: a workflow-aware controller beats the best baseline | **not supported in practice** | WL-A −0.051 wf/s [−0.079, −0.017] vs fixed L = 16. The WL-M OR-criterion pass came only through short-class p95, while goodput fell |
| H4: black-box control keeps less of the gain | **partly supported** | The app-aware controller keeps 100%, but a pure black-box token budget also keeps 98%. Telemetry added nothing |

**Unexpected findings:**
- Decode contention binds **before** the KV cliff under a latency SLO. A controller that admits up to KV capacity is therefore beaten by a fixed limit (L = 16) or AIMD on TTFT.
- Aging in the workflow-aware policy is harmful under overload; removing it improves short-class p95 by 36.9%.

**Negative results:** H1b, H2 and H3 failed, and H4 was only partly supported. The B05 OR criterion turned out, once applied, to let a goodput regression pass; this weakness is disclosed (E15-D26).

**Limitations:**
- Onset rules were written after the B02 data (both reported).
- The closed loop cannot separate delay from load.
- Black-box mode is simulated by blocking telemetry; it is not a managed service.
- Open-loop goodput varies widely between seeds (AIMD 0.21–0.59).

**Practical implications:**
- Any admission control rescues an overloaded native server (+0.18 wf/s on WL-A).
- Simple concurrency limits beat KV-edge budgeting under latency SLOs.
- Engine KV telemetry is not needed in decode-bound regimes.

## E1.5s: Token-budget generalization across workload shapes (formerly "E1.6")

**Status:** closed at G-E1.5s-P1 (2026-12-07). **P1 complete; P2 deferred by the research owner** (not completed, not failed). **Report:** `docs/e1_5s/final_report.md`, `docs/e1_5s/gate_report.md`.

**Research questions:**
- RQ1 (P1): does a token budget calibrated on W0 generalize to unseen workload shapes?
- RQ2–RQ4 (adaptation, value of observability, adaptation cost): **not tested** (P2 deferred).

**Configuration:**
- 367 runs: 36 B00 + 34 B01-cal + 60 B01-orc + 237 B01, all OK; about 30.6 GPU-h.
- 16 workloads, each varying one dimension from W0. Controllers: C0 native, C1 L = 20, C1b AIMD-TTFT, C2 budget 50,192, plus an oracle O1. Seeds 831–833.
- Serving mode S-obs (observability flags on).

**Hypotheses:**

| H | Verdict | Key number |
|---|---|---|
| H1: a W0-calibrated budget does not necessarily generalize | **supported, narrowly** (C) | Regret ≥ 0.10 with CI excluding 0 on OUT-L, EQ-P, EQ-D. After Holm (15 contrasts) only EQ-P remains (0.101, p_Holm = 0.019) |
| H2–H5 | **not tested** (P2 deferred) | — |

**Unexpected findings:**
- The optimal budget points in **both directions**: the prefill-heavy EQ-P wants 0.5× the budget, decode-heavy shapes want 1.5×. No single fixed value fits.
- A KV-token budget beats a count limit on long-context shapes but loses on bursts (B-3 −0.08, B-5 −0.12, every seed).

**Negative results and weaknesses:**
- Token-volume matching **did not equalize load**: decode-heavy shapes are overloaded under every controller, the oracle included (attainment ≤ 0.42).
- C1 and C2 were calibrated at the grid edge.
- The oracle used a single seed.
- The NeurIPS MLForSys'26 bottleneck-shift paper could not be read.

**Practical implications:** a budget that counts KV tokens measures KV pressure, not serving pressure. Prefill-heavy and decode-heavy shifts call for opposite corrections.

## E1.6: Single-GPU, single-session multi-agent workflow topology characterization

**Status:** complete (2026-12-07, T16-D14). **Report:** `docs/e1_6/final_report.md`, `docs/e1_6/gate_report.md`. Deep analysis: `docs/e1_6_deep_analysis.md`.

**Research questions:**
- RQ1: latency by topology.
- RQ2: GPU use, batching and KV.
- RQ3: prefix reuse and cumulative tokens.
- RQ4: efficiency at matched work.
- RQ5: shared vs independent context.

**Configuration:**
- **Topologies:** T1 sequential; T2 fan-out k ∈ {2, 4, 8}; T3 loop n ∈ {1, 2, 3}; T4 hybrid (exploratory only).
- **Regimes:** matched output tokens (synthetic) and natural (120 real tasks).
- **Runs:** 91 runs and 1,818 workflows: 63 confirmatory (B01–B04, seeds 911–913), 3 natural (B05), 19 pilot (B00) and 6 exploratory (X01). No kept run has a failed workflow; one B05 attempt was retried under the runner's rule.
- **Cost model** (frozen in B00): e2e = 35 ms + 0.18 ms × uncached + 20.1 ms × output, R² = 0.99996.

**Hypotheses (C):**

| H | Verdict | Key number |
|---|---|---|
| H1: T2k4 ≤ 0.60 × T1 (D-heavy) | **supported** | 0.391 [0.389, 0.393] |
| H2: fan-out gains shrink with light outputs and with k | **supported; (b) marginal** | light − heavy = 0.213; k = 8 gain / k = 4 gain = 0.497 (threshold 0.5) |
| H3: loops ≥ 1.05 × T1 at matched work | **inconclusive by rule; magnitude not met** | 1.006 and 1.012 (CI excludes 1, but an order of magnitude below the prediction) |
| H4: KV peak < 0.5 | **supported** | Max gauge 0.060; ledger bound 0.203 |
| H5: P3 − P0 cached fraction ≥ 0.20 in loops | **supported** | +0.400 (n = 2), +0.298 (n = 3) |
| H6: partition and layout effects within ±10% | **supported (equivalence margin)** | Partition / shared 1.056; P0 / P3 1.047 |

**Findings (C unless marked):**
- **Fan-out** cuts matched-work latency to 0.59 / 0.39 / 0.29 of T1 (heavy) and 0.73 / 0.60 / 0.54 (light).
  - Energy per workflow falls in step with latency, because board power is flat at about 305 W.
  - The structure ratio carries all of the effect: demand ratios are 1.005–1.03.
- **Loops** cost exactly their added tokens (structure ratio 1.000–1.004).
- **Layout and context:** under APC, partitioned context is 5.6% *slower* than shared context, because prefix sharing is lost.
- **Natural regime (X, one seed):** T2k4r costs 1.095× wall at 2.05× demand; T3n2 costs 1.57×. Accuracy 73.3 / 75.0 / 70.0%, with no detectable difference.
- **T4 hybrid (X):** composes multiplicatively within 1–2%.

**Unexpected findings:**
- Fan-out is an energy win, not only a latency win. P0 predicted "latency, not efficiency"; that prose was withdrawn before the confirmatory data (T16-D13).
- Loop overhead at matched work is about 1%, not ≥ 5%.

**Negative results:**
- H3 magnitude.
- No quality benefit from redundant fan-out or from a revision round (X).
- nvidia-smi utilization does not discriminate between topologies (86–95% everywhere).

**Limitations:**
- Synthetic fixed-length outputs in B01–B04.
- One session only.
- 4,096-token context.
- B05 has one seed and n = 120.

**Practical implications.** On a decode-bound GPU with batch headroom, decomposable work should be fanned out, and context should be shared, not partitioned. Loops should be budgeted by their tokens, not by any structural penalty.

---

## Confirmatory vs exploratory vs pilot at a glance

| Experiment | Confirmatory (pre-registered rule) | Exploratory | Pilot |
|---|---|---|---|
| E1 | B04–B09 register (3 runs per condition) | B07 D/E interpretations; mechanism inference (tier I) | B07 pilot |
| E1.5 | H1, H1a, H1b, H2, H2a, H3, H4 (B01–B06) | Ablations; aging effect; WL-I comparison | 49 pilot runs (λ, grids) |
| E1.5s | H1 (B01) | C2 vs C1, C1b vs C2, C2 − C0 (not Holm-corrected) | B00, B01-cal, B01-orc |
| E1.6 | H1–H6 (B01–B04) | B05 natural regime; X01 T4; all of `results/review/` | B00 (19 runs) |
