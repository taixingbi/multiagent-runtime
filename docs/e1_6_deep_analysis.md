# E1.6 Deep Analysis: Topology on One GPU, One Session

Research review, 2026-12-07 (CPU only). Sources:
- confirmatory: `results/e1_6/tables/main.json` (B01–B04, verdicts by pre-registered rules);
- natural regime: `b05.json`;
- pilot: `b00.json`;
- exploratory: `x01.json`;
- new post-hoc analyses: `results/review/e16_extras.json` and `results/review/cross_itl.json`.

**Everything marked [post hoc] was computed after the confirmatory analysis, is exploratory and changes no verdict.**

**Scope rule.** Matched-output results (B01–B04) hold the total output tokens and documents fixed across topologies. They describe how *structure* uses the GPU for a given amount of generation. They do **not** say that natural workflows with these topologies will be faster. Natural workflows change how much is generated (B05: T2k4r generates 2.05× the work). Nothing below generalizes matched-work numbers to natural workflows.

## 1. Sequential vs parallel

### 1.1 Latency reduction and its limits (C)

| Point | k = 2 | k = 4 | k = 8 | Serial P + V share of T1 [post hoc] | Amdahl limit (k → ∞) |
|---|---|---|---|---|---|
| D-heavy (E = 1,024) | 0.592 | 0.391 | 0.291 | 0.174 | ≈ 0.17 |
| D-light (E = 256) | 0.734 | 0.604 | 0.540 | 0.448 | ≈ 0.45 |

**[post hoc] An Amdahl model with the measured decode slowdown predicts every ratio within 0.005–0.019.**

- Predicted wall = T1's serial P + V time + T1's executor phase × s(k) / k, where s(k) is the measured per-step decode slowdown.

| k | s(k) | Predicted, heavy | Observed, heavy | Predicted, light | Observed, light |
|---|---|---|---|---|---|
| 2 | 1.000 | 0.587 | 0.592 | 0.725 | 0.734 |
| 4 | 1.017 | 0.384 | 0.391 | 0.589 | 0.604 |
| 8 | 1.053 | 0.283 | 0.291 | 0.521 | 0.540 |

- The small residual (0.5–2%) is extra prefill: each branch reprocesses its slice of input, the uncached ratio is 1.15–1.27, and the cost model charges this.
- **Reading.** On this GPU the decode step barely slows up to batch 8 (+5%). The **only** limit on fan-out in one session is the serial share of the pipeline: the planner and verifier, which cannot be split. This is why light outputs gain less (H2(a)), and why going from k = 4 to k = 8 recovers only about half of what k = 2 → 4 did (H2(b) = 0.497).
- H2(b) sits on its threshold *because* it is mostly arithmetic. With a serial share σ and near-flat s(k), r(k) ≈ σ + (1 − σ)/k. That makes [r(4) − r(8)] / [r(2) − r(4)] ≈ (1/4 − 1/8) / (1/2 − 1/4) = 0.5 exactly, nudged slightly by s(k). The "marginal" verdict is therefore a property of 1/k, not a fragile empirical edge.

### 1.2 Effective decode batching (C)

| Point | k = 2 | k = 4 | k = 8 |
|---|---|---|---|
| Heavy | 1.73 | 2.72 | 3.85 |
| Light | 1.40 | 1.74 | 2.00 |

- The effective batch, time-weighted over the workflow, stays well below k. The serial phases run at batch 1 and dilute the average, so it is a workflow-level summary, not the executor-phase batch (which is k).
- Aggregate decode throughput rises from 48.7 (T1) to 82, 124 and 167 tok/s (heavy, k = 2 / 4 / 8).

### 1.3 Energy (C, descriptive metric added before B01 data, T16-D13)

| Point | T1 | k = 2 | k = 4 | k = 8 |
|---|---|---|---|---|
| Heavy, energy per workflow | 7.72 kJ | 4.53 kJ (0.59) | 2.95 kJ (0.38) | 2.18 kJ (0.28) |
| Light, energy per workflow | 2.83 kJ | 2.04 kJ (0.72) | 1.67 kJ (0.59) | 1.48 kJ (0.52) |

- Board power stays at 297–312 W in every condition, so energy per workflow is approximately wall × constant power.
- That is a property of a GPU that draws near-full power even at batch 1. Under a power-proportional GPU, or one already saturated by other tenants, the energy gain would not follow latency. In multi-session serving the gain becomes a throughput-per-joule question (see `cross_experiment_findings.md` §2).

### 1.4 Light vs heavy

Light outputs gain less for one reason: serial share (45% vs 17%). The decode step slowdown is the same in both (s(8) = 1.053 vs 1.060) [post hoc]. A workload's fan-out benefit can therefore be predicted from **one number per workflow**: the fraction of its output tokens that are parallelisable.

### 1.5 Answer quality under different structures (X; one seed, n = 120)

| | T1 | T2k4r (redundant, T = 0.7, majority vote) | T3n2 (revise round) |
|---|---|---|---|
| Accuracy | 73.3% | 75.0% | 70.0% |
| Math / QA | 85.0 / 61.7 | 90.0 / 60.0 | 90.0 / 50.0 |
| vs T1 (only this correct / only T1 correct) | — | 6 / 4 (p = 0.75) | 4 / 8 (p = 0.39) |
| Verifier decisions | 108 accept / 12 revise | 100 accept / 20 revise | see below |

**[post hoc] Executor agreement in T2k4r predicts correctness.**

| Candidates agreeing | Tasks | Accuracy |
|---|---|---|
| 4 | 87 | 81.6% |
| 3 | 16 | 75.0% |
| 2 | 13 | 53.8% |
| 1 | 4 | 0% |

- This is the known self-consistency signal (Adaptive-Consistency, ESC, Dynasor's certaindex; see `research_gap_analysis.md`). It is not new, but it shows the signal exists in this pipeline at no extra cost, because the k samples are batched.

**[post hoc] The revision round in T3n2 broke more answers than it fixed.**

| Round-1 answer | Final answer | Tasks |
|---|---|---|
| correct | correct | 80 |
| wrong | wrong | 28 |
| wrong | correct | 4 |
| correct | wrong | 8 |

- Verifier decisions were accept/accept 88, accept/revise 20, revise/accept 7 and revise/revise 5. The second-round verifier issued "revise" in 25 of 120 workflows.
- The net −4 is consistent with known self-correction failure modes, but n is far too small to claim it (McNemar p = 0.39).

**Correctness overlap [post hoc].** The three topologies agree on correctness for 88–92% of tasks, and 24 tasks are wrong under all three. Topology changes few answers in this pipeline.

**What survives:** none of the quality differences. With the power E1 computed (about 430 tasks to detect 6.7 points), B05 can only exclude large effects (about ≥ 10 points).

## 2. Loops

### 2.1 Iteration overhead (C)

| Setting | Wall / T1 | Structure ratio | Reading |
|---|---|---|---|
| Matched work (B01): T3n2 | 1.006 [1.001, 1.010] | 1.001 | real overhead, about 0.6% |
| Matched work (B01): T3n3 | 1.012 [1.008, 1.017] | 1.002 | real overhead, about 1.2% |
| Unmatched work (B03): n = 2 | 1.68–1.70 | 1.000–1.004 | the loop costs its tokens |
| Unmatched work (B03): n = 3 | 2.35–2.41 | 1.000–1.004 | the loop costs its tokens |

The H3 prediction (≥ 5%) assumed that re-reading the growing transcript would be expensive. With APC and P3 it is not.

### 2.2 Context growth and append-only layout [post hoc, B03 ledger medians]

| Request | P3 input | P3 uncached | P3 TTFT | P0 input | P0 uncached | P0 TTFT |
|---|---|---|---|---|---|---|
| Executor, round 1 | 1,482 | 194 | 73 ms | 1,230 | 1,230 | 261 ms |
| Executor, round 2 | 2,244 | 200 | 76 ms | 1,559 | 345 | 108 ms |
| Executor, round 3 | 3,006 | 201 | 79 ms | 1,872 | 342 | 109 ms |
| Verifier, round 3 | 3,513 | 262 | 99 ms | 2,186 | 331 | 111 ms |

- **P3 grows context about 760 tokens per round** (the full transcript), but the **uncached part stays constant at about 200 tokens**. Per-round prefill cost is therefore O(new tokens), not O(context).
- **P0 grows only about 315 tokens per round** (shorter history), but every round pays about 340 uncached tokens. The round-1 verifier pays its full 1,560 tokens, because the role-first header breaks the prefix.
- **Trade-off not visible in the H5 verdict.** P3 fills the 4,096-token window about 2.4× faster. In B03 (600-word documents) the round-3 verifier is already at 3,513 tokens. A fourth round would not fit, and T16-D11 had to shrink documents to make n = 3 fit at all.
  - So the append-only layout buys cheap prefill at the price of loop depth under a fixed context limit.
  - With a longer context (or a larger model with more prefill cost per token) this trade-off changes, and it is untested.
- The wall-time value of P3 in loops is only 1.8–2.7%, because prefill (0.18 ms/token) is two orders of magnitude cheaper than decode (20.1 ms/token).

### 2.3 Matched-output vs natural behaviour

- **Matched output:** a loop is a free re-partitioning of the same tokens, at +0.6–1.2%.
- **Natural regime:** every round adds a full executor and verifier generation. T3n2 cost 1.57× wall and 1.62× energy, with no accuracy gain, and 4 fixed vs 8 broken answers.
- **Practical conclusion:** in natural workflows the cost of a loop is decided by how many rounds actually run and how much each generates. The structure itself costs almost nothing. A loop is only worth its tokens if revisions improve answers, which B05 did not show.

## 3. Hybrid (T4; exploratory, X01, seed 902, 10 workflows per run)

| Run | Observed / T1 | Predicted (T2 ratio × T3 ratio) | Error |
|---|---|---|---|
| T4k2n2 | 0.601 | 0.596 | +0.8% |
| T4k4n2 | 0.400 | 0.393 | +1.8% |
| T4k2n2, P0 | 0.618 | — | P0 / P3 = 1.028 |

- **Interaction:** none beyond the components. Fan-out sets the executor-phase speedup, and the loop adds its (matched) 1% and a second serial verifier. This is what the Amdahl model in §1.1 predicts: the hybrid's serial share is planner + 2 verifiers.
- **Predictability:** yes, to within 2%. The same cost model (cost per uncached token, cost per output token, measured s(k)) would predict any composition of these primitives in one session.
- **Further experiments?** In single-session, matched work: **no.** The composition result is clean, and further T4 runs would re-measure arithmetic. T4 becomes interesting only where the components stop being independent:
  - under multi-session load, where s(k) is no longer flat;
  - or in the natural regime, where verification decides how many rounds and branches run (quality-aware control).

  Both belong to the next-stage candidates, not to more E1.6.

## 4. Which pilot findings survived confirmation

| Pilot claim (B00, seed 901, 10 workflows) | Pilot | Confirmatory (3 seeds × 20 workflows) | Survived? |
|---|---|---|---|
| T2k2 / T2k4 / T2k8, heavy | 0.593 / 0.392 / 0.291 | 0.592 / 0.391 / 0.291 | yes, within 0.001 |
| T3n2 / T3n3 slightly above T1 | 1.005 / 1.012 | 1.006 / 1.012 | yes |
| Light T2k4 | 0.603 | 0.604 | yes |
| Effective batch 1.73 / 2.72 / 3.85 | as listed | 1.73 / 2.72 / 3.85 | yes |
| Energy T2k4 2.9 kJ, T2k8 2.2 kJ | as listed | 2.95, 2.18 kJ | yes |
| Partition slower than shared (3 workflows) | 10.3 vs 9.8 s | 1.056 [1.054, 1.057] | yes |
| KV gauge about 0.04 for every k | 0.041 | max 0.060 | yes |
| T4 composes multiplicatively | X01 only | not tested confirmatorily | exploratory only |
| Natural T2k4r 1.12×, T3n2 1.62× (10 tasks) | as listed | 1.095×, 1.572× (120 tasks, X) | yes (direction and size) |
| Natural accuracy 8 / 7 / 6 of 10 | as listed | 73.3 / 75.0 / 70.0% | **no:** the pilot ordering (T1 > T2r) reversed; neither is significant |

**Why the pilot predicts so well:** within-run variation of workflow wall time has a median CV of 0.22% (max 0.51%) [post hoc]. The system is near-deterministic at batch ≤ 8 in one session. That is also why intervals are narrow: they reflect determinism, not large samples.

## 5. What E1.6 does *not* show

- Anything about multi-session contention. Fan-out's speedup draws on batch headroom that other sessions would consume (`cross_experiment_findings.md` §2).
- Anything about natural workflows' latency for a given topology, beyond three B05 data points.
- Anything about quality differences under 10 points.
- Anything beyond 4,096 tokens, one 7B model and one RTX 3090.
