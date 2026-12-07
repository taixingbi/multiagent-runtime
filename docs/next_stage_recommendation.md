# Next-Stage Recommendation (Research Planning Gate)

Research review, 2026-12-07 (CPU only). This document asks for a decision; it starts nothing. Nothing below is approved. Every option needs the owner's authorization.

## Ranked recommendation

| Rank | Direction | Why here |
|---|---|---|
| **1** | **D (narrowed), with B as its control half: "intra-workflow parallelism under inter-workflow contention" on one GPU** | Directly joins the two best-validated models in the repository: E1.6's Amdahl/batching model (±2%) and E1.5's footprint/contention findings. Makes a falsifiable prediction no experiment has tested. Reuses existing code; 15–25 GPU-h; moderate novelty against MASSys, MAServeBench and InfraMind |
| 2 | E: black-box control under shift, but **as a CPU-only offline screen first** (cost-model-weighted budget replayed on existing E1.5s traces) | Strong evidence and high practical value. E1.5s P2 itself stays deferred; the offline screen costs 0 GPU-h and tells the owner whether resuming P2, or a reduced variant, is worth 40 GPU-h |
| 3 | C: quality-aware orchestration | Real signal in B05 (agreement → accuracy), but crowded literature, and a powered study needs a larger task set and 25–40 GPU-h. Best treated later as a module of rank 1 (agreement is free in isolation, costly under load) |
| 4 | B standalone | Single-session topology selection is answered by E1.6's arithmetic, and InfraMind and Dyserve occupy the load-aware version |
| 5 | A: E2 multi-GPU | No direct evidence, high overlap with existing routers, highest infrastructure cost, and not authorized |

**Not recommended:** extending the E1.6 matrix (more T4, more layouts, more k). Its pilot predicted the confirmatory results within 0.001, and the remaining single-session questions are arithmetic.

## Rank 1 in detail: candidate E1.7 (name for the owner to choose)

### Central question

On one GPU shared by concurrent agent workflows, when does fan-out inside a workflow stop reducing latency or energy, and can that crossover be predicted from single-session measurements plus a contention model?

### Hypotheses (drafts, to be frozen at a P0 gate; not pre-registered here)

| H | Statement |
|---|---|
| D-H1 | At matched work, the fan-out latency ratio r(k, c) rises toward 1 as the number of concurrent sessions c grows. The crossover c* where r(4, c) ≥ 0.9 lies where the total running batch (≈ c × effective batch) reaches the knee of the contention curve |
| D-H2 | A model fitted only on (i) E1.6-style single-session runs and (ii) a step-time curve s(b, prefill mix) measured once predicts r(k, c) within a pre-set error (for example 10%) on held-out (k, c) points |
| D-H3 | Under a fixed SLO, a **width-adaptive policy** that lowers k as load rises beats every fixed k on SLO-goodput (workflows meeting the SLO per second), and is within a set margin of the best fixed k at each load |
| D-H4 | Under KV pressure (long documents near the E1.5 cliff), **partitioned** branch context beats shared context on throughput, reversing E1.6 H6. Single variable; the sign is predicted by footprint |
| D-H5 | In mixed cohorts (T1 + T2k4 + T3n2 sharing the GPU), a workflow-count limit (E1.5's best baseline) under-counts fan-out-heavy load. A limit in cost-model units (Σ concurrent decode streams, or cost-seconds) restores SLO attainment |

### Design sketch (for a protocol, not a frozen one)

- **Fixed:** S-orig on gpu-node-1, no restart; the E1.6 runner and work points (D-heavy and D-light, 800 words); matched output tokens. Closed-loop concurrency first (as in E1.5 B01), then one open-loop arm.
- **Factors:**
  - k ∈ {1, 2, 4, 8} × c ∈ {1, 2, 4, 8, 16} × {heavy, light} × 3 seeds = 120 runs;
  - plus a KV-pressure arm (2,400-word documents; c around the predicted c*) for D-H4: 2 contexts × 3 loads × 3 seeds = 18 runs;
  - plus mixed cohorts and policies for D-H3 and D-H5: about 30 runs.
- **Measures:** everything E1.6 recorded (critical path, effective batch, energy, cached fraction, KV gauge and bound), plus E1.5's KV events at the pressure arm. **SLO-goodput** and **energy per completed workflow** are primary.
- **Baselines:** fixed k ∈ {1, 2, 4, 8}; E1.5's best admission baselines (fixed L, AIMD on TTFT) for D-H5; native vLLM.
- **Pilot rule:** as in E1.6. A pilot at seed 901 fixes the c grid and the SLO; the pilot is never pooled.
- **Quality:** none in the core (matched synthetic work). An optional natural arm reuses B05's tasks to check direction only.

### Cost

| Part | Runs | GPU-h (estimate) |
|---|---|---|
| Pilot and validation | about 20 | 1.5 |
| r(k, c) grid | 120 | 9–12 |
| KV-pressure arm (D-H4) | 18 | 2–3 |
| Mixed cohorts and policies (D-H3, D-H5) | about 30 | 3–5 |
| Optional natural direction check | 3–6 | 1–2 |
| **Total** | **about 190** | **about 15–25** |

CPU preparation: about 1 day (cohort driver, width policy, contention-model fit, protocol). Expected wall clock: 2 days including gates.

### Risks

- **MASSys or a 2026 venue paper may already contain a width × load sweep.** Mitigation: a full-text read of MASSys §4–5 and Appendix D before P0 freeze, and a venue search (MLSys / EuroSys / ATC 2026).
- **The crossover may be trivially where the batch saturates.** That is still a predictive, falsifiable result, but a modest one. The policy (D-H3, D-H5) is the part with practical value.
- **A single model and GPU** limit generality (`paper_roadmap.md` lists a second configuration as the main missing experiment).

## Rank 2 in detail: offline screen for direction E (CPU only, 0 GPU-h)

Replay E1.5s B01 traces (recorded per-request tokens and timings) through a discrete-event model that charges requests by the E1.6 cost model and the measured contention curve. Compare a KV-token budget with a cost-seconds budget on regret per shape. Outcomes:

- **Clear regret reduction on EQ-P and OUT-\*:** propose a small GPU confirmation (about 5–8 GPU-h) as an alternative to resuming full P2.
- **No reduction:** report as a negative result. P2's deferral then needs no revisiting on this ground.

Caveat: simulation fidelity is validated only below the cliff (E1 B08). Simulated results are never presented as measurements.

## What the owner needs to decide

1. Approve, modify or reject **rank 1** (candidate E1.7) through a P0 gate: protocol, literature re-check, frozen hypotheses. CPU only, as for E1.6.
2. Optionally approve the **rank 2 offline screen** (CPU only).
3. Confirm that E2 (multi-GPU) and E1.5s P2 stay unauthorized and deferred.

Standing constraints remain: one GPU, no Bedrock or AWS, no push without an explicit request, E1/E1.5/E1.5s/E1.6 immutable, and source repositories untouched.
