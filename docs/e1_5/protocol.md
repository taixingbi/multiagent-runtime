# E1.5 Experimental Protocol (v1, frozen at the end of B00, 2026-12-04)

Governing instruction: `approvals/execution/e1_5_authorization.md`. E1 (tag `e1-single-gpu-pass`) is the reference baseline and is read-only. Changes to this protocol are logged as E15-Dxx in `docs/e1_5/decisions.md`; confirmatory manifests are frozen with sha256 before they run.

## 1. Hypotheses (stated before data; each may be rejected)

| ID | Hypothesis | Rejected if |
|---|---|---|
| H1 (RQ1) | The throughput cliff is caused by KV capacity exhaustion: the cliff concurrency c* scales with KV pool size and with per-workflow footprint | c* does not move monotonically with capacity (B02), or the cliff appears while peak KV < 0.95 |
| H1a | Lost throughput comes mainly from prefix recompute after eviction of **finished, cached** blocks, not from preemption of running requests | eviction-before-reuse events (BlockRemoved of a parent's blocks before its child's prefill) explain < 50% of the lost cached tokens |
| H1b | Synchronized arrivals amplify the cliff: E1 used a single wave of 32 workflows | sustained closed-loop runs show the same throughput as E1's single-wave runs (within 10%) |
| H2 (RQ2) | Dependency delay lowers survival of a parent's prefix only under pressure | survival is independent of delay at high pressure, or depends on delay at low pressure |
| H2a | Workflow dependency information predicts reuse beyond request-level information | a predictor using stage and delay does not beat one using only request size and arrival (AUC gain < 0.05) |
| H3 (RQ3) | A workflow-aware admission controller beats the best conventional baseline on goodput or short-class p95 | the gain over the best of baselines 2–5 is not significant, or is below the acceptance threshold frozen at G-E1.5A |
| H4 (RQ4) | Application-aware black-box retains most (≥ 70%) of the white-box gain; pure black-box retains less | measured retention |

## 2. Workloads (reused from E1; no parallel or iterative expansion)

Sequential Planner → Executor → Verifier (E1 W2 runner) with the MAFB v1 prompts and synthetic documents. There are 64 fixed output tokens unless B02 varies them. Real-task correctness spot checks use E1's 120 tasks.

| ID | E1 origin | Definition |
|---|---|---|
| WL-A | B07 B | W4, P2, 2,400-word documents, distinct per workflow |
| WL-B | B07 D | W5, P3, 2,400-word documents, 50% of workflows share documents |
| WL-C | B07 A | W4, P2, 1,200-word documents |
| WL-M | B07 E | WL-A long class mixed with a 300-word short class; class is fixed per client slot |
| WL-I | new | Matched independent requests: same input-length distribution and arrival process as WL-A's three stages, but every request has a unique document, so there is no dependency and no reuse |

## 3. Run designs

- **Sustained closed loop (B01–B04).** There are c client slots, and each slot starts its next workflow when the previous one ends. N = max(48, 3c) workflows per run. **Steady-state window:** from the c-th completion to the submission of the last workflow. Steady-state throughput is completions in the window divided by the window length. Makespan throughput is also reported, for comparison with E1. Slot starts are staggered over the first 2 s to avoid E1's synchronized wave. The E1-style single wave is kept as an explicit condition for H1b.
- **Open loop (B05–B06).** Poisson workflow arrivals at rate λ for a fixed 240 s offered period, then drain with a 120 s cap. Arrivals use the same seed under every policy (matched offered workload). Workflows not finished by the cap count as incomplete.
- `/reset_prefix_cache` runs before every run. Every run has a distinct seed, and therefore distinct documents.

## 4. Metrics and definitions

- **Workflow latency:** from workflow *arrival*, not admission, to the verifier's last token. It includes orchestrator queueing, admission wait and scheduler overhead.
- **Goodput:** workflows completed within the SLO per second of offered period. Rejected, deferred-past-cap and incomplete workflows count as failures. **SLO per class = 4 × the class's isolated c = 1 median workflow latency** (measured in B01 and B04, frozen at G-E1.5A).
- **TTFT** p50/p95/p99 per role. **ITL:** inter-chunk gaps from per-chunk client timestamps (new in E1.5), reported as the per-request mean and the p99 gap.
- **Server telemetry:**
  - KV usage, running and waiting requests, preemptions, prefix hits and queries, and the queue, prefill and decode histograms, from 1 s `/metrics` polling;
  - KV residency histograms (`--kv-cache-metrics`);
  - per-block events (`--kv-events-config`, ZMQ: `BlockStored` and `BlockRemoved`).
- **GPU:** utilisation, memory and power (`nvidia-smi`, 1 s). **GPU utilisation is never used as a measure of useful work.** Useful work is reported as non-recomputed prefill tokens plus decode tokens per second.
- **Parent-prefix survival:** for each dependent request, whether the parent's blocks (by hash) received `BlockRemoved` between the parent's end and the child's prefill (directly measured), and the child's `cached_tokens` relative to the token-level bound (as in E1).
- **Lost cached tokens:** the bound minus cached tokens, per run.

## 5. Evidence tiers

| Tier | Meaning | Examples |
|---|---|---|
| **M**, measured | A validated counter or event directly records the quantity | `BlockRemoved` events, preemption counter, `cached_tokens`, client timings |
| **D**, derived | Computed from M quantities by a stated formula | lost cached tokens; survival from the event join |
| **I**, inferred | A mechanism consistent with M and D but not recorded directly | causal attribution of lost throughput |

Every finding in the reports carries its tier. **`vllm:prompt_tokens_recomputed_total` is never used as evidence (E1).** New telemetry is promoted to M only after the validation in §6.

## 6. Telemetry validation (B01-T, before any confirmatory run)

1. **Overhead.** The observability flags must not change behaviour. WL-A runs at c = 16 and c = 24, 3 runs each, with the flags on and off. The pass criteria:
   - mean throughput and TTFT p50 within ±3%;
   - `cached_tokens` sums identical at c = 16 and within ±3% at c = 24 (E15-D11);
   - preemption counts within ±1.

   If this fails, the flags are used only in separately labelled diagnostic runs.
2. **Event consistency.** BlockStored − BlockRemoved − AllBlocksCleared reconciles with cached-block occupancy. `BlockRemoved` = 0 in runs where peak KV < 0.5 and nothing is evicted. A controlled probe (fill → evict → re-query) produces the expected events.
3. **Event-loss check.** The ZMQ sequence numbers must have no gaps.
4. **Residency histograms** are present and change. Because they are sampled at 1% by default, they are used only descriptively.

## 7. Serving configurations

| ID | Command delta from the original | Use |
|---|---|---|
| S-orig | none (E1's exact command, APC on, util 0.80, 4,662 blocks) | restore target; flags-off arm of the overhead test |
| S-obs | `--kv-cache-metrics --kv-events-config '{"enable_kv_cache_events":true,"publisher":"zmq","endpoint":"tcp://127.0.0.1:5557"}'` | default for E1.5 measurements, if §6 passes |
| S-cap-k | S-obs + `--num-gpu-blocks-override k` (k ≈ 0.5× and 0.75×) and, for 1.5×, `--gpu-memory-utilization 0.90` | B02 capacity |

Each configuration has one instance, on one GPU (gpu-node-1). There are no vLLM source changes. The original command is restored at the end and verified by preflight `args_match`.

## 8. Baselines (B05), all at the orchestrator, none modifying vLLM

1. **Native:** every arriving workflow is admitted at once.
2. **Fixed concurrency limit:** at most L workflows in flight. L is tuned on pilot seeds only.
3. **Token budget:** admit while the estimated in-flight token footprint stays at or below B tokens.
4. **KV threshold:** admit while measured KV usage is below θ. White-box only.
5. **Adaptive concurrency:** AIMD on the in-flight limit driven by observed TTFT (black-box signal).
6. **Workflow-aware predictive:** designed after G-E1.5A from validated findings. Candidate signals:
   - stage;
   - future dependent demand (remaining agents × predicted tokens);
   - parent-prefix retention value;
   - waiting time and fairness.

Every baseline gets the same tuning budget (pilot seeds disjoint from confirmatory seeds), so that the comparison is fair.

## 9. Observability conditions (B06)

The scheduler receives an `Observation` built by a mode-specific filter:

- **white:** server metrics + workflow graph;
- **black:** only per-request client timings, token counts and errors;
- **app-aware black:** black + workflow topology, expected context lengths, and history from **earlier runs**, never from the current server.

In black modes the scheduler holds no `/metrics` handle. The client wrapper raises an error if a metrics call is attempted, and a unit test enforces this. The measurement poller writes only to disk and is invisible to the scheduler. Simulated black-box results are **not** claims about any managed service (e.g. Bedrock).

## 10. Statistics

- The run is the unit of replication. There are ≥ 3 independent runs per confirmatory condition.
- 95% percentile bootstrap CIs over runs, plus min and max.
- Effect sizes are reported as differences and ratios, with CIs.
- Policy comparisons are paired by seed (same arrival trace). They use the paired bootstrap of per-seed differences, plus an exact sign test as a check.
- Pilot, diagnostic and mock results are stored separately and never pooled with confirmatory data.
- Every condition in a frozen manifest is reported, including null and negative ones.

## 11. Gates

| Gate | When | Pass criteria |
|---|---|---|
| G0 | end of B00 | literature with novelty boundary; this protocol; plan; ETAs |
| G-T | in B01, before the confirmatory runs | §6 validation passes, or the fallback is documented |
| G-E1.5A | after B04 | the characterization summary answers the 5 required questions. Acceptance criteria for B05 are frozen: a minimum effect vs the best baseline (default ≥ 10% goodput, or ≥ 20% short-class p95), significance at paired 95% CI, and no class starved. Mechanisms not supported are dropped |
| G-E1.5B | after B05 | the scheduler evaluated against all baselines; acceptance criteria applied as frozen (a pass or a reported negative result; **a negative result does not fail the gate**) |
| G-E1.5 | B07 | completeness and integrity, as for G-E1: all frozen manifests run or explicitly failed; telemetry validated; E1 untouched; original serving restored; tests pass; progress and timing complete |

A scientific gate fails, and execution stops, if data integrity is violated: invalid telemetry used as M, unfrozen manifests used as confirmatory, or contamination between conditions.
