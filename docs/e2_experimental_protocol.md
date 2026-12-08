# E2 — Multi-GPU Multi-Agent Runtime: Experimental Protocol (proposed)

Status: **proposed at G-E2-P0, 2026-12-08. Not frozen; no GPU data collected.** The protocol is frozen, with any owner changes, in a commit made before the first GPU request of V01.

Companion documents:
- `e2_infrastructure_report.md`: the replicas and their differences;
- `e2_literature_review.md`: prior work and novelty risk;
- `e2_execution_plan.md`: phases, budget, approvals.

Planning model: `scripts/e2_budget.py`, output in `results/e2/planning/budget_model.json`.

## 1. Question and scope

**Question.** For **one** multi-agent workflow at a time, when does spreading its agents over **two independent replicas** of the same model beat keeping them on one GPU? How much redundant prefill, GPU time and energy does distribution cost?

**In scope:**
- Qwen2.5-7B-Instruct on two RTX 3090s (gpu-node-1 = GPU 1, gpu-node-2 = GPU 2);
- one vLLM instance per GPU, with native automatic prefix caching;
- a single session, meaning one workflow in flight;
- topologies T1 sequential, T2 parallel, T3 loop and T4 hybrid (E1.6 definitions);
- the A2 / P3 append-only context layout (E1.8-Context): role instructions once, then the full history.

**Out of scope:**
- tensor or pipeline parallelism;
- cross-replica KV transfer;
- multi-session or multi-tenant load;
- heterogeneous models;
- context compression (closed by E1.8);
- explicit prefix precomputation (closed by E1.7);
- AWS, Bedrock, RL and training;
- dynamic placement (§9; not implemented).

## 2. Established findings used, not re-tested

- vLLM shares a cold prefix among same-batch requests (E1.7-Prefix).
- Precomputing a prefix gives nothing extra (E1.7-Prefix).
- A2 beats the tested compression strategies (E1.8-Context).
- On one GPU, parallel executors gain from continuous batching (E1.6 H1), and the decode step barely slows to batch 8: s(2) = 1.000, s(4) = 1.017, s(8) = 1.053 (E1.6).
- Cost model: e2e = 35 ms + 0.18 ms × uncached input + 20.1 ms × s(b) × output (E1.6).

**The central prior.** Moving half of a balanced, decode-bound parallel stage of k branches to a second GPU can shorten that stage by at most s(k)/s(k/2) − 1. That is 0% at k = 2, 1.7% at k = 4 and 3.5% at k = 8. Meanwhile it adds redundant prefill on the second GPU and keeps a second board at near-full power. E2 is designed to test this prior where it should hold, and to find where it breaks.

## 3. Placement strategies

All placements are **static**: fixed before the workflow starts, and never changed in response to measured results. The orchestrator sends each request to the placement's GPU. A request runs as soon as its dependencies finish, exactly as in E1.6, so placement changes only where requests run, never when they become ready.

| Id | Name | Rule |
|---|---|---|
| **B1-G1** | Single-GPU co-location on GPU 1 | Every request on GPU 1. Primary baseline |
| **B1-G2** | Single-GPU co-location on GPU 2 | Every request on GPU 2. Hardware and serving calibration; run at three reference cells only (§5, M1) |
| **B2** | Round-robin | Requests alternate G1, G2, G1, … in **issue order** within the workflow, starting at G1. Issue order is deterministic: planner; executors by branch index; verifier; next round. Ignores locality, cost, role and dependencies (beyond correctness) |
| **B3** | Topology-aware static | **Serial chain on the home GPU (G1); split only a parallel stage.** Planner and verifier always on G1. In a parallel stage of k executors, branches are assigned by LPT (longest declared output budget first, to the less-loaded GPU) over the declared budgets. With equal budgets the tie-break is contiguous halves: branches 1…⌈k/2⌉ on G1, the rest on G2. This is a CPOP-like rule (literature review §1.3) |

**Per-topology B3 assignments:**
- **T1 sequential:** P, E, V all on G1, so **B3 ≡ B1-G1**. Not run separately.
- **T3 loop:** all rounds on G1, so **B3 ≡ B1-G1**. Not run separately.
- **T2 parallel, k = 4:** P → G1; E1, E2 → G1; E3, E4 → G2; V → G1 (the brief's example).
  - Imbalanced budgets: LPT. The straggler (768 / 96 / 96 / 96) gets the 768-token branch alone on G1 and the three 96-token branches on G2.
- **T4 hybrid:** each round's parallel stage is split as in T2. Each round's verifier is on G1.

**Where B2 and B3 coincide.** No cell of §5 gets identical assignments from the issue-order rule and the split rule:
- B2 puts the T1 executor, every T2 and map-reduce verifier, and the round-1 T4 verifier on G2. B3 never places a planner or verifier on G2.
- B2 interleaves a parallel stage's branches across GPUs (E1 → G2, E2 → G1, …), while B3 uses contiguous halves or LPT.

No cell is dropped for B2 = B3. B3 = B1 in serial cells is already accounted for above.

## 4. Hypotheses (pre-registered predictions; values from the planning model)

Ratios are paired per task: the placement's wall time over B1-G1's for the same task and seed (§8). "CI" is a 95% bootstrap interval over tasks.

| H | Statement | Planning-model prediction | Rule |
|---|---|---|---|
| **H1** serial | For T1 and T3, distribution only costs: B2 / B1 > 1 | T1 light 1.034; T1 light L = 2,048 1.052; T3 n = 4 1.026 | **Supported** if every serial cell has ratio > 1.00 with CI lower > 1.00 |
| **H2** decode-bound fan-out | For balanced T2/T4 stages with a shared context, no multi-GPU placement gains ≥ 3% | B3 / B1: k2 1.017, k4 1.016, k8 1.020, k4 light 1.040, T4 1.023 | **Supported** if every such cell has B3 / B1 CI lower > 0.97. **Refuted** if any cell has ratio ≤ 0.95 with CI upper < 0.97 |
| **H3** cost | Distribution raises GPU-busy seconds and active board energy per workflow in every cell, including those where it wins on wall time | busy GPU-s ratio 1.03–1.56 (parallel cells ≈ 1.5) | **Supported** if active-energy ratio > 1.0 (CI lower > 1.0) in ≥ 90% of multi-GPU cells |
| **H4** prefill-heavy decomposition | Map-reduce stages with long, distinct per-branch inputs gain from a second GPU | B3 / B1: k4 0.878, k8 0.797 | **Supported** if k8 ratio ≤ 0.90 and k4 ratio ≤ 0.95, both with CI upper below threshold |
| **H5** redundant prefill | Redundant prefill (Σ uncached over both GPUs − B1 uncached, same task) matches the placement-aware model to within ±10%; it is about one shared prefix per extra GPU touched, not one per request | e.g. T2k4 heavy: 1,772 tokens (B3); T1 light: 1,772 (B2) | **Supported** if median |measured / predicted − 1| ≤ 0.10 across cells (block-granularity rounding allowed) |
| **H6** straggler and imbalance | With one long branch, no static placement shortens wall by > 3%: the straggler's decode is serial | skewed B3 / B1 0.996; straggler 0.998 | **Supported** if CI lower > 0.97 for both cells |
| **H7** warm affinity | When the shared prefix is warm only on G1, any placement touching G2 pays the cold prefix. When it is warm on both, the penalty vanishes | warm-G1 B3 / warm B1 1.037; warm-both B3 / B1 0.994 | **Supported** if warm-G1 ratio − warm-both ratio ≥ 0.02 (CI > 0) at L = 2,048 |
| **H8** topology-aware ≥ round-robin | B3 is never slower than B2, and is faster in serial cells | B3 / B2 ≈ 1.00 in parallel cells, ≈ 0.97 in serial cells | **Supported** if B3 / B2 ≤ 1.01 in every cell |
| X1 (exploratory) | Wide fan-out (k = 16) is where s(k) may steepen | s(16) = 1.15 is an **assumption**; ratio 1.016 | No rule; reported, with s(16) measured in V01 |

**Prediction direction.** E2 expects **co-location to win or tie almost everywhere**, and distribution to pay only in prefill-heavy decomposition. This is a falsifiable bet: H2 and H6 fail if a second GPU helps decode-bound stages more than s(k) implies.

## 5. Experimental matrix (compact; 53 cell × placement runs, 672 workflows)

**Defaults.**
- Synthetic fixed-length outputs (`ignore_eos` + `min_tokens`, E1 synthetic documents).
- Planner P = 128 output tokens; verifier V = 64 per round.
- Shared prefix L = 1,024 tokens ("medium").
- Cold start: both GPUs reset before every workflow.
- A2 layout.
- 12 workflows per cell: 2 seeds × 6 tasks, with the same tasks in every placement of the cell.

Light and heavy are defined by executor output: heavy E = 1,024 workflow total, light E = 256 total (E1.6 D-heavy / D-light).

| Block | Cell | Placements | Purpose |
|---|---|---|---|
| **M1** topology × placement | T1 light | B1-G1, **B1-G2**, B2 | serial; GPU calibration |
| | T2 k2 / k4 / k8 heavy (balanced, decompose, shared) | B1-G1, B2, B3; **+B1-G2 at k4** | fan-out width; calibration |
| | T2 k4 light | B1-G1, B2, B3 | output workload |
| | T3 n4 (A2, E = 128 and V = 64 per round, growing context) | B1-G1, B2 | multiple loop rounds; per-round metrics |
| | T4 k4 n2 heavy, matched | B1-G1, B2, B3 | hybrid |
| **M2** shared-prefix length | T2 k4 heavy, L = 256 and L = 2,048 | B1-G1, B2, B3 | short / long prefix (medium is in M1) |
| | T1 light, L = 2,048 | B1-G1, B2 | serial with long prefix |
| **M3** imbalance | T2 k4 skewed: 448 / 320 / 192 / 64 | B1-G1, B2, B3 (LPT) | imbalanced executors |
| | T2 k4 straggler: 768 / 96 / 96 / 96 | B1-G1, B2, B3 (LPT) | straggler |
| **M4** prefill-heavy decomposition | Map-reduce k4 and k8: each mapper reads its own ≈ 2,800-token document slice, outputs 64; the reducer sees only the k summaries; L = 256 | B1-G1, B2, B3 | realistic decomposition with distinct required subtasks; H4 |
| | T2 k16 light (64 per branch), shared | B1-G1, B3 | X1: wide fan-out |
| **M5** cold / warm | T2 k4 heavy, L = 2,048, warm on both | B1-G1, B2, B3 | warm upper bound |
| | same, warm on G1 only | B2, B3 (B1 reference = warm-both B1, identical since B1 uses only G1) | affinity, H7 |
| | T1 light, L = 2,048, warm on G1 only | B1-G1, B2 | affinity in a serial chain |
| **M6** natural decomposition | T2 k4 partition, natural outputs (MAFB roles, JSON, max 768), 24 HotpotQA tasks (each executor gets a different evidence partition) | B1-G1, B2, B3 | realistic task decomposition; answer correctness and completion |

**Not in the matrix, and why:**
- the full Cartesian product (topology × k × L × output × balance × cache × rounds ≈ 1,300 cells);
- T1 heavy (predictable from T1 light plus the cost model);
- T3 with B1-G2;
- n = 2 loops (n = 4 per-round data covers rounds 1–4);
- matched-work loops (E1.6 H3 showed loops ≈ T1).

Every dimension the brief lists is varied at least once against the M1 reference point:

| Dimension | Varied in |
|---|---|
| topology | M1 |
| k | M1, M4 |
| L | M2 |
| output | M1 |
| balance and straggler | M3 |
| cold / warm | M5 |
| rounds | M1 T3, T4 |
| real decomposition | M4, M6 |

**Comparability.** Within a cell, prompts, dependencies, task semantics, output budgets and seeds are identical across placements; only the GPU per request differs. This is tested offline before V01 (§10).

## 6. Measurements

| Metric | Source | Definition |
|---|---|---|
| End-to-end workflow latency | client | first request issued → last response (E1.6 `wall_s`) |
| Per-agent latency, TTFT | client ledger, per request | e2e, TTFT, inter-chunk gaps; each row carries `gpu` |
| Critical path, orchestration | ledger | E1.6 definitions; orchestration = wall − critical path |
| Prefill computation | ledger + server | uncached = input − `cached_tokens` per request and per GPU. Reconciled with `prompt_tokens_by_source{local_compute}` deltas per GPU per workflow; single session makes the deltas exact |
| Cached / uncached input per GPU | same | per GPU per workflow |
| **Redundant prefill** | ledger, paired | Σ_GPU uncached(placement) − uncached(B1-G1), same task and seed. Also from an offline replay of the request manifest's token ids through a per-GPU block-hash model (16-token blocks), which attributes each redundant block to the segment it came from |
| Decode throughput | ledger | output tokens per GPU ÷ that GPU's decode-active time |
| Per-GPU utilization, power, clocks, temperature | `nvidia-smi` on each node, 100 ms | sampler per node, NTP-synced |
| Per-GPU KV usage | `/metrics` poll per node, 0.25 s | peak `kv_cache_usage_perc`, cross-checked by the ledger upper bound |
| Network and routing overhead | V01 + ledger | V01: TTFT of identical warm requests local vs remote; per workflow, orchestration_s by placement |
| Straggler completion | ledger | slowest executor end − fastest executor end in a stage; the straggler's own e2e |
| **GPU-seconds per workflow** | ledger | (a) allocation: wall × GPUs the placement uses (B1 = 1, B2/B3 = 2); (b) busy: Σ_GPU union of that GPU's request intervals |
| **GPU energy per workflow** | samplers | (a) active: Σ_GPU ∫ power over that GPU's busy intervals; (b) total: Σ both boards ∫ power over the workflow wall, including the idle board. Idle board power is measured in V01. nvidia-smi averages ≈ 1 s (E1.6 caveat), so energy is reported per cell, not per request |
| Answer correctness, completion | M6, local scoring | HotpotQA EM/F1 via `src/e1/evaluate.py`; gold answers never leave this machine; completion = all requests ok and parseable |
| Output identity | manifest | fraction of requests whose greedy output text is identical across placements (engine determinism check; expected high under H-A, lower under H-B) |

**Local reuse vs cross-GPU KV transfer.** All reuse measured in E2 is a local prefix-cache hit on the GPU that computed the tokens. There is no transfer path, so cross-GPU reuse is zero by construction, and every token a replica lacks appears as redundant prefill. Transfer is out of scope.

## 7. V01 validation (go/no-go before the matrix)

Run on both GPUs after the approved harmonization option. Budget ≈ 15–20 min wall.

| Check | Pass condition |
|---|---|
| Config parity | `cache_config_info` and launch args as frozen; tokenizer probe identical |
| Cache control | Reset works on both GPUs (a repeat request after reset has 0 cached tokens). Under H-0, `cache_salt` isolation instead |
| Accounting | Per-request `cached_tokens` sums equal `prompt_tokens_by_source{local_cache_hit}` deltas on both GPUs (E1.7p reconciliation) |
| Calibration per GPU | Prefill ms/token at 512 / 2,048 / 3,072 uncached; decode step s(b) for b = 1, 2, 4, 8, 16 (16 is new, for X1). Under H-A: GPU 1 vs GPU 2 s(1) within 3% and prefill within 10%. Otherwise recorded as a covariate |
| Network | Local vs remote TTFT difference for identical warm requests: median ≤ 2 ms |
| Samplers | Both nodes' samplers running; clock offset between nodes ≤ 20 ms (NTP; checked by bracketing requests) |
| Idle power | Each board's idle power with the model loaded (for total energy) |
| Placement plumbing | One workflow per placement and topology; the ledger's `gpu` field matches the placement rule for every request |
| Determinism | Same cell, same task, run twice under B1-G1: identical outputs and identical uncached counts |

Any failure stops E2 for an owner decision. V01 data are not pooled into M1–M6.

## 8. Analysis and decision rules

- **Unit and pairing.** A task under all placements of its cell is one matched set. Placements run in a rotated order per task (ABC, BCA, CAB, …) within a run, so drift and thermal state are balanced across placements.
- **Ratios.** Per-task ratio vs B1-G1. Cell estimate = median of the 12 per-task ratios; 95% CI by bootstrap over tasks (10,000 resamples). Seeds are reported separately as a stability check (E1.6: per-seed ratios agreed to ±0.003).
- **Multiplicity.** H1, H2, H4, H6 and H8 are decided by magnitude thresholds plus CIs, not by p-values, as in E1.6.
- **Cell verdict:**
  - **multi-GPU beneficial** if best multi-GPU ratio ≤ 0.90 (CI upper < 0.95);
  - **co-location preferred** if B1 is better (ratio > 1.00, CI lower > 1.00), or within ±3% (equivalence) while using fewer GPU-seconds;
  - **otherwise unresolved.**
- **Cost.** Each cell's wall ratio is reported next to its busy GPU-second ratio, both energy ratios, and redundant prefill tokens. A cell where distribution wins on wall but loses on energy is reported as a trade-off, not a win.
- **Model check.** The planning model's predicted ratios (`budget_model.json`) are compared with measured ratios. Large misses (> 3 points) are analysed. The model is updated **only after** all M blocks are complete, and labelled post hoc.

## 9. Gate for the future dynamic cache-aware placement candidate (not implemented)

**GO for a dynamic-placement study** only if all three hold:
1. **Opportunity:** at least one cell is *multi-GPU beneficial* (§8) **and** at least one is *co-location preferred*, so the best placement depends on the workload.
2. **Headroom over a static rule:** a **static cost-model selector**, frozen now, captures < 90% of the oracle gain. The selector picks B3 when the planning model predicts B3 / B1 < 0.97, else B1-G1. The oracle gain is the summed wall saving of the best measured placement per cell. If the selector captures ≥ 90%, a one-line static rule suffices and a dynamic mechanism is not justified.
3. **Cost:** the oracle's wall saving is not fully offset by its energy increase. Report joules saved or spent per second saved. A GO needs at least one cell where distribution reduces both wall and active energy, **or** owner acceptance of the latency-for-energy trade.

**Otherwise NO-GO.** E2 would then conclude with a static placement guideline:
- co-locate by default;
- split only prefill-heavy parallel stages;
- never round-robin.

## 10. Implementation plan (P1, CPU; nothing implemented yet)

- `src/e2/placement.py`: B1/B2/B3 assignment functions (pure, unit-tested against §3).
- `src/e2/runtime.py`: a thin extension of `src/e16/topology.Workflow`, where `call()` takes a GPU-selected client. It also adds the map-reduce topology (M4) and the A2 layout from `src/e18c/context.py`.
- Two-endpoint client (two instances of `src/e1/client`), dual samplers (node-local nvidia-smi per node, launched over SSH), per-GPU metrics deltas, warm-up modes.
- `scripts/e2_run.py` and `scripts/e2_analyze.py`; manifests with sha256; `tests/test_e2.py`. The tests cover:
  - placement rules per topology, including LPT and the tie-break;
  - prompts identical across placements;
  - the ledger `gpu` field;
  - B3 ≡ B1 in serial topologies;
  - the redundant-prefill replay on mock data.

## 11. Limitations (known before data)

- **Two hosts, not one.** "Multi-GPU" here means two single-GPU nodes on 1 GbE, so there is no NVLink or PCIe peer path. This is fine for recompute-only replicas, but it rules out any transfer comparison.
- **Replica mismatch** unless H-A is approved (infrastructure §3–4).
- **Single session.** A second GPU's main value, serving more concurrent workflows, is excluded by scope. E2 says nothing about throughput under load.
- **Decode-bound regime.** A 7B model on a 3090 is far from compute-saturated at batch ≤ 8, and that flat s(k) drives the predictions. Larger models or prefill-heavy workloads move the crossover.
- **Energy resolution.** The nvidia-smi ≈ 1 s averaging window makes per-workflow energy coarse for short workflows. It is reported per cell.
- **Synthetic outputs** in M1–M5. Quality is only measured in M6, which has 24 tasks: differences under about 25 points are undetectable (as in E1.8).
- **Static placements only.** Nothing here tests runtime rebalancing, work stealing or migration.

---

## 12. Amendment 1 (owner approval at G-E2-P0, 2026-12-08)

Written 2026-12-08 07:38 ET, before any E2 GPU request. It takes effect at the freeze commit, which is made after V01 and before M1. Sections 1–11 are kept as proposed. Where this amendment differs, it governs.

### 12.1 Owner decisions

| # | Decision |
|---|---|
| D1 | **Option H-A.** gpu-node-2 runs vLLM 0.17.1 in a **separate** conda env, `e2vllm0171`, built from node-1's exact `pip freeze` (176 packages, python 3.11.15). It uses node-1's launch: `--dtype float16 --max-model-len 4096 --gpu-memory-utilization 0.80 --enable-prefix-caching --enable-prompt-tokens-details`, `VLLM_SERVER_DEV_MODE=1`, and block size 16 and chunked prefill 2,048 by default. The owner's `vllm` (0.34.0) and `vllm0171` envs are not modified |
| D2 | The gpu-node-2 server may be stopped and restarted for E2, then restored with the owner's exact launch command. gpu-node-1 is neither modified nor restarted |
| D3 | The **full** matrix (§5) is approved, including M6, M5 warm-both, M2 L = 256 and the k16 cell |
| D4 | Benchmark cap: **3.0 h wall and 6.0 reserved GPU-h**, covering V01 and M1–M6. Environment preparation (P2) is timed and reported **separately** |
| D5 | All E2 traffic uses the wired 10.10.10.x network. **Round-trip time and achieved TCP bandwidth** between the nodes are measured and recorded (V01 plus a bandwidth test), as input for a possible later E3 on KV transfer |
| D6 | A2 context and native APC are the default configuration |
| D7 | The dynamic-placement gate is amended (§12.2) |
| D8 | Analytical predictions are hypotheses. V01 re-measures s(b) on both GPUs, and the predictions are recalibrated before the freeze (§12.3) |
| D9 | Infrastructure alignment and V01 complete before the matrix. The amended protocol is frozen before confirmatory data |
| D10 | Stop at the E2 baseline evaluation gate. No dynamic scheduling, no E3 |

### 12.2 Amended §9: dynamic-placement gate

The energy veto (§9 criterion 3) is **removed**. Each cell is evaluated on four separate axes, and none vetoes another:

| Axis | Measure per cell and placement |
|---|---|
| (a) Latency | Median and p90 workflow wall; paired ratio vs B1-G1 with a bootstrap CI (§8) |
| (b) Resource efficiency | Busy GPU-seconds, active board energy and total board energy (both boards, idle included) per workflow; redundant prefill tokens |
| (c) SLO attainment | Share of workflows with wall ≤ SLO, for **SLO-tight = 0.90 ×** and **SLO-base = 1.00 ×** the cell's B1-G1 median wall. Thresholds are fixed per cell from B1-G1 data |
| (d) Latency–energy Pareto | The set of placements not dominated on (median wall, median active energy per workflow), plus the marginal cost in joules per second saved for any placement faster than B1-G1 |

**GO for a future dynamic-placement study** needs both:
1. **Opportunity:** at least one cell where a multi-GPU placement gives a **meaningful latency improvement** (median wall ratio ≤ 0.90 with CI upper < 0.95, **or** SLO-tight attainment higher by ≥ 25 percentage points), **and** at least one cell where co-location is preferred. The best placement must depend on the workload.
2. **Headroom:** the frozen static cost-model selector (§9.2) captures < 90% of the oracle latency gain.

**Outcomes:**
- If (1) holds but (2) fails: **NO-GO for a dynamic mechanism**, and the static selector rule is recommended instead.
- If (1) fails: **NO-GO**.

Energy and GPU-second costs are reported alongside every verdict as the price of the latency gain. A latency gain that costs more energy is **not** rejected for that reason.

### 12.3 Revalidated predictions (D8)

V01 measures s(b) for b ∈ {1, 2, 4, 8, 16} and prefill ms/token on **both** GPUs. Before the freeze, the planning model's s(b) table is replaced by the V01 values; s(16) was an assumption until then. The model is rerun and saved as `results/e2/planning/budget_model_v01.json`. The P0 predictions (`budget_model.json`) are kept unchanged, so both prediction sets are reported against the data.

**The "maximum benefit of splitting parallel decode" bound,** s(k)/s(k/2) − 1, is itself treated as a hypothesis. The M1 T2 cells test it directly by comparing a stage's executor-phase duration under B1-G1 (k branches on one GPU) with B3 (k/2 per GPU). The bound is reported as measured. If B3 shortens the executor phase by more than the V01 bound plus 2 points in any T2 cell, the bound is reported as refuted.

The H1–H8 thresholds and rules (§4) are unchanged.

### 12.4 Implementation clarifications (fixed before data)

- **Shared-prefix length** is set by synthetic document words, calibrated with `/tokenize` on node-1. 200 / 800 / 1,600 words give 287 / 1,034 / 2,043 tokens of documents, which are L short / medium / long. Map-reduce slices are 2,000 words, about 2,526 tokens.
- **Warm conditions:** after both resets, the planner's exact prompt (system + shared documents + planner template) is prefilled with `max_tokens = 1` on the warm GPU(s). This is untimed and recorded in the workflow row.
- **Resets:** **both** GPUs are reset before every workflow, under every placement, B1 included. The counter snapshots for both GPUs are taken after the warm-up and immediately before and after the workflow.
- **T4:** the verifier budget is V = 64 **per round**, not split.
- **Map-reduce:** each mapper's slice is in its private note. The reducer (verifier) sees the plan plus the k summaries, never the slices.
- **M6 decomposition:** every executor sees the same shared context, which stays cacheable, and is assigned a different contiguous **evidence partition** (document indices) in its private note, "carry out part i of the plan". Outputs are MAFB JSON with max_tokens = min(768, 4,096 − prompt).
- **Orchestrator:** runs on gpu-node-1 and addresses GPU 1 as `http://10.10.10.1:8000` (same host) and GPU 2 as `http://10.10.10.2:8000`. GPU 1 is sampled by node-1's nvidia-smi (100 ms). GPU 2 is sampled by an nvidia-smi on node-2, started per block by the driver. `/metrics` is polled on both every 0.25 s.
- **Runs:** one run = one cell × one seed: 6 tasks × the cell's placements, in a rotated order per task. M6 is split into two runs of 12 tasks.

### 12.5 V01 result and freeze (2026-12-08 07:50:21–07:57:17 ET, 416 s)

V01 passed every check in §7. Data: `results/e2/raw/val/V01/v01.json`. It is not pooled with M1–M6.

| Check | GPU 1 (node-1) | GPU 2 (node-2, `e2vllm0171`) | Pass |
|---|---|---|---|
| Config | vLLM 0.17.1, block 16, util 0.80, 4,662 blocks (3.98 GiB), chunked 2,048 | identical | yes |
| Tokenization (chat + 1k-token document probes) | — | identical ids | yes |
| Reset | repeat 1,040 cached → after reset 0 | repeat 1,040 → after reset `null` (vLLM omits zero; treated as 0) | yes |
| Accounting (client `cached_tokens` vs server `local_cache_hit`) | 1,984 = 1,984 | 1,984 = 1,984 | yes |
| Prefill | 0.2025 ms/token (TTFT 141 / 444 / 653 ms at 544 / ≈2,050 / 3,074 tokens) | 0.1994 ms/token (131 / 427 / 636 ms) | yes (Δ 1.5%) |
| Decode step at b = 1 | 19.77 ms | 19.64 ms | yes (Δ 0.7%) |
| s(b), b = 2 / 4 / 8 / 16 | 1.000 / 1.007 / 1.035 / 1.099 | 0.993 / 1.010 / 1.024 / 1.097 | measured (s(16) was assumed 1.15) |
| Network, from node-1: `/health` p50; `/tokenize` (2k tokens) p50 | 0.32 ms; 6.1 ms | 0.33 ms; 7.0 ms | yes |
| Clock (NTP offset) | −0.8 ms | −4.0 ms | yes (≤ 20 ms) |
| Idle board power, model loaded | 29.6 W | 9.7 W | recorded (enters total energy) |
| Busy board power (util > 80%) | 311 W | 301 W | recorded |
| Placement plumbing (13 workflows: T1, T2k4, T3n4, T4, MR k4 × placements) | ledger `gpu` = rule in all | | yes |
| Determinism: same task twice on one GPU | identical outputs | identical | yes |
| Same task on GPU 1 vs GPU 2 | 5 of 6 node outputs identical (floating-point differences across devices) | | recorded |

**Network (D5)** is in `results/e2/config/network.json`:
- 941 Mbit/s achieved TCP throughput per direction (1 GiB over HTTP, single stream);
- RTT 0.38 / 0.42 ms average.
- At 57,344 B of fp16 KV per token, moving one token's KV takes about 0.49 ms over this link, against about 0.20 ms to recompute it. This is recorded for E3.

**Recalibrated predictions (D8)** are in `results/e2/planning/budget_model_v01.json`, using s(b) averaged over both GPUs, a 19.71 ms step and 0.201 ms/token. The measured bound on splitting a balanced decode stage, s(k)/s(k/2) − 1, is:

| k | Bound |
|---|---|
| 2 | −0.3% (no benefit) |
| 4 | +1.2% |
| 8 | +2.1% |
| 16 | +6.7% |

The P0 predictions shift by ≤ 0.013 in every cell. The direction of every hypothesis is unchanged.

**Frozen static selector for §12.2 (2):** choose B3 when `budget_model_v01.json` predicts B3 / B1 < 0.97, else B1-G1. That is B3 for MRk4 and MRk8, and B1-G1 everywhere else.

**Freeze.** This protocol (§1–§12) and `configs/e2/manifest.json` (38 runs, 672 workflows, `cells_sha256` in the file) are frozen by the commit containing this section. No confirmatory data had been collected at that point.
