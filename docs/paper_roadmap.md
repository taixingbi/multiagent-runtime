# Paper Roadmap

Research review, 2026-12-07 (CPU only).

## Can the existing experiments support one coherent paper?

**Not as a single paper.** The four experiments answer two different questions:

- **Line 1, admission and capacity under multi-workflow load** (E1 → E1.5 → E1.5s P1): when and why multi-agent serving collapses on one GPU, and what control fixes it.
- **Line 2, workflow structure on a GPU** (E1.6 → candidate E1.7): how a workflow's topology uses the GPU, alone and under contention.

E1 (layout and cache characterization) is the shared foundation, and both lines cite it. Forcing all four into one paper would bury the strongest result of each line.

## Paper 1: the capacity cliff (ready to write, with gaps)

**Central question.** Is the multi-agent KV-capacity cliff predictable, what work is lost past it, and does capacity-aware admission control pay off under latency SLOs?

**Candidate titles:**
- "Predictable Cliffs, Unhelpful Budgets: KV Capacity and Admission Control for Multi-Agent LLM Workflows on One GPU"
- "When KV Capacity Is Not the Bottleneck: An Empirical Study of Multi-Agent Serving on a Commodity GPU"

**Contributions (all measured; none is a new mechanism):**
1. A pre-registered, causal test: the cliff onset follows pool / per-workflow footprint within ±8% across 4 pool sizes and 2 footprints (E1.5 H1).
2. Mechanism: the loss is recompute of finished parents' evicted prefixes, shown with per-block KV events joined to dependency edges. It is not preemption (E1.5 H1a). Stock counters miss it (E1).
3. Negative results:
   - dependency delay alone does not evict (H2);
   - KV-edge admission loses to simple concurrency limits under SLOs, because decode binds first (H3);
   - telemetry adds nothing as a control signal (H4).
4. Generalization: a fixed token budget mis-fits workload shapes in opposite directions (E1.5s H1, narrow).
5. Layout, not cache policy, decides reuse (E1).

**Missing experiments:**
- a second model or GPU (generality);
- realistic output-length distributions (all E1.5 runs use 64-token outputs);
- E1.5s P2 (adaptation under shift), which is **deferred**. The paper can stand without it if RQ2–RQ4 are stated as future work.

**Required baselines (present):** native vLLM, fixed limit, token budget, KV threshold, AIMD-TTFT. **Missing:** a published controller re-implemented faithfully (for example CONCUR's AIMD on KV and hit rate) on the same traces.

**Threats to validity:**
- one 7B model and one 3090;
- synthetic documents;
- 3 seeds with high open-loop variance;
- onset rules written after data (disclosed);
- the weak OR criterion (disclosed);
- simulated black-box mode.

**Venues:**
- characterization tracks: IISWC, ISPASS;
- workshops: EuroMLSys, MLSys workshops, the NeurIPS MLForSys workshop;
- possibly SoCC.

A main-track systems venue would need the missing generality experiments.

## Paper 2: topology on a shared GPU (needs candidate E1.7)

**Central question.** How does multi-agent workflow topology use one GPU, and when does intra-workflow parallelism stop paying as inter-workflow load rises?

**Candidate titles:**
- "Fan Out or Admit More? Workflow Topology and Contention for Multi-Agent LLMs on One GPU"
- "The Amdahl Ceiling of Agent Workflows: Topology, Batching and Contention on a Commodity GPU"

**Contributions:**
1. **E1.6 (in hand).** At matched work, single-session topology effects are almost entirely structural.
   - An Amdahl model with the measured decode slowdown predicts fan-out latency within 2%.
   - Energy falls with latency.
   - Loops cost only their tokens under APC and append-only layouts.
   - Partitioned context is slower than shared.
   - Hybrids compose multiplicatively.
2. **E1.7 (proposed).** The crossover where fan-out stops paying under concurrent load, predicted from single-session measurements and validated. Plus a width-adaptive policy and a cost-unit admission limit, evaluated against fixed widths and E1.5 baselines.
3. **Natural-regime direction check** (in hand, exploratory): redundant fan-out costs about 10% latency for 2× work; one revision round costs 57% with no accuracy gain at n = 120.

**Missing experiments:**
- E1.7 (above);
- one more model or GPU configuration, to show the model transfers (re-fit s(k), σ);
- a natural-workflow benchmark slice (for example MAServeBench traces, if licensing allows) for external validity.

**Required baselines:**
- fixed widths;
- E1.5 admission baselines;
- the MASSys or MAServeBench setting for comparison of rankings, where reproducible;
- Skeleton-of-Thought-style parallel decoding as the mechanism reference.

**Threats to validity:**
- matched synthetic outputs;
- near-deterministic system: narrow CIs from determinism, not sample size;
- 4,096-token context;
- client-side measurement;
- nvidia-smi utilization is uninformative, so energy is board power only.

**Venues:**
- with E1.7 and a second configuration: MLSys or EuroSys (short paper), or IISWC;
- E1.6 alone: a workshop paper (EuroMLSys, an MLSys workshop).

## Possible paper 3 (only if pursued): quality-aware orchestration

Not supported by current evidence beyond exploratory B05 signals. It would need a powered task set (≥ 500 tasks per arm) and a distinct systems angle against Dynasor and adaptive-consistency work. It is not planned.

## Sequencing

| Step | Work | GPU |
|---|---|---|
| 1 | Paper 1 draft from existing data (figures in `results/e1_5/figures/`; E1.5s P1 tables) | none |
| 2 | Candidate E1.7 P0 gate (protocol, literature re-check of MASSys §4–5 and 2026 venues) | none |
| 3 | E1.7 execution, if approved | 15–25 GPU-h |
| 4 | Generality configuration for both papers (one more model or GPU) | to be estimated; needs approval |
| 5 | Paper 2 draft | none |
