# Research Gap Analysis: Candidate Directions A–E

Research review, 2026-12-07 (CPU only).

**Literature depth tags:**
- **[RV]:** re-verified in this review against the arXiv abstract page, plus a partial verbatim read of the HTML full text (the rest by model summary, as marked).
- **[PR]:** read in an earlier phase review (`docs/e1_5/`, `docs/e1_5s/`, `docs/e1_6/literature_review.md`; tags as recorded there).
- **[SN]:** search snippet only. Do not use for novelty claims.

**Novelty statements follow one rule:** "in the papers read, X was not found", never "first". Venue proceedings (OSDI, SOSP, NSDI, EuroSys, MLSys, ASPLOS 2026) were not searched systematically.

## 0. Newly checked literature (2026-12-07)

| Work | Depth | What it does | Relevance |
|---|---|---|---|
| **InfraMind** (Kabir, Zheng, Lou; arXiv 2606.11440 v2, Oct 2026) | [RV] verbatim to §5.2 | "At arrival, a planner selects the collaboration graph using task information, load and the time budget." Graph = "topology, agent count and roles", fixed at arrival. Per-call model and strategy choice from refreshed telemetry. vLLM on two B200s, five models. Measures latency and accuracy; no energy found | **Direct overlap with B** (load-aware topology choice). Differences: heterogeneous multi-model fleet, accuracy-driven, no matched-work isolation of structure, no single-GPU batching model |
| **Dyserve** (Qian et al.; arXiv 2607.02942 v2, Sep 2026) | [RV] verbatim to §4.3; later sections by summary | Compiler builds per-node variants; "the runtime selects variants using live backend pressure". DAG frozen before execution ("bounded loops unrolled"). 4B/9B/27B models on H200, four-GPU node [summary]. Accuracy +3–9 points, 1.1–6.8× latency. No cache-aware planning found | Overlap with B and C (quality jointly with latency). It does not vary width or loop count at runtime |
| **MASSys**, "The Evaluation Substrate Matters" (Zheng et al.; arXiv 2611.28671 v1, Nov 2026) | [RV] verbatim to §4.2 | Benchmark across serving substrates (vLLM-, SGLang-, Continuum-style; Orla) on 2×/4×H200. Workflows include chain, star, fan-in/fan-out, FSM. "The Star workflow falls from first to fourth in mean-latency rank under KV-cache pressure." Records task- and service-level outcomes | **Direct overlap with D:** topology rankings change under contention. Differences: datacenter GPUs, natural workflows, no matched work, no width sweep found |
| **MAServeBench** (Qiu et al.; arXiv 2610.40293 v2) | [RV] verbatim §1–6.3; [PR] earlier | 32/64/128 users; fork-join, loop and debate templates; A800 and others. No width or iteration sweep found; quality not compared across topologies | Overlap with D (multi-session, multi-topology) |
| **Dynasor / Certaindex** (Fu et al.; arXiv 2412.20993; NeurIPS 2025 poster per the conference page) | [SN] | Serving system that tracks reasoning queries and uses a certainty proxy to allocate compute, stopping early; reports up to 50% compute savings | **Direct overlap with C** (quality-aware compute allocation in serving) |
| Adaptive-Consistency (Aggarwal et al.; arXiv 2305.11860); ESC (Li et al., 2024); ReASC (arXiv 2601.02970); CASE (Findings EMNLP 2026) | [SN] | Agreement- or confidence-based early stopping of sampling | Overlap with C: the E1.6 agreement signal is their mechanism |
| Preble (arXiv 2407.00023); Ray Serve prefix-aware router (docs); CacheRoute (arXiv 2608.19677); SkyWalker (arXiv 2505.24095); "A Year in LLM Serving" (arXiv 2608.13573) | [SN] | Prefix-cache-aware routing across replicas; locality vs load balance | **Direct overlap with A** |
| Presage (arXiv 2611.36851), Nalar (arXiv 2601.05109), Scepsy (arXiv 2604.15186), Chimera (arXiv 2603.22206) | [SN] | Server-aware agent serving: configuration, scheduling, placement | Overlap with B and A; cluster-scale |

## 1. Direction A: E2, multi-GPU runtime (two RTX 3090s, cache-aware routing, cross-GPU workflows)

| Criterion | Assessment |
|---|---|
| Existing evidence | **Indirect only.** E1/E1.5 show reuse matters under pressure and the cliff follows pool / footprint; two pools would double c*. No multi-GPU data exists |
| Research gap | Cache locality vs load balance on **commodity** GPUs without NVLink, with **workflow-dependent** prefixes (parent → child), under the cliff model |
| Literature overlap | **High.** Preble, CacheRoute, Ray Serve, SkyWalker, SGLang/llm-d/Dynamo routers [SN] already address locality vs balance. KV transfer is covered by Mooncake, Llumnix, LMCache [PR] |
| Potential novelty | **Low–moderate.** The likely contribution is "pool / footprint per replica + dependency affinity predicts the best router", a confirmatory extension of E1.5 H1 |
| Practical value | Moderate: two-GPU commodity serving is common in labs |
| Implementation complexity | **High.** Second GPU, two vLLM instances, a router, cross-GPU dependency tracking, KV transfer over PCIe (vLLM 0.17.1 KV connectors need configuration not yet validated here). Also the standing constraint "gpu-node-1 only" |
| GPU-h estimate | About 30–50 GPU-h (×2 GPUs), plus 3–5 days of infrastructure |
| Infrastructure | A second 3090 (location unconfirmed), router service, KV-connector validation, two-instance telemetry |
| Publication contribution | Workshop-level characterization at best, unless paired with a stronger idea |
| **Authorization** | **Not authorized** (E2). Out of scope for this review |

## 2. Direction B: topology-aware orchestration (runtime topology selection, dynamic fan-out, loop management)

| Criterion | Assessment |
|---|---|
| Existing evidence | **Strong for single session:** the Amdahl model predicts fan-out within 2%; T4 composes multiplicatively; loops cost their tokens. Selection in one session is therefore **solved by arithmetic**: fan out decomposable work, as wide as s(k) stays flat |
| Research gap | Selection only becomes non-trivial **under load**, where s(k) and admission interact (→ D), or when **quality** depends on structure (→ C) |
| Literature overlap | **High.** InfraMind (load-aware graph at arrival) [RV]; Dyserve (pressure-driven variant choice) [RV]; Presage, Nalar [SN]; Parrot, LLMCompiler, Teola [PR]; Skeleton-of-Thought for the batching mechanism [PR] |
| Potential novelty | **Low as a standalone single-session study.** Moderate only as the control half of D: a width policy derived from a validated cost model on one GPU, vs fixed widths |
| Practical value | High in principle (agent frameworks pick fan-out blindly) |
| Implementation complexity | Low: the E1.6 runner already parameterizes k, n, layout and context |
| GPU-h estimate | Standalone: 5–8 GPU-h. As part of D: +3–5 GPU-h |
| Publication contribution | Weak alone; useful as a section of a D paper |

## 3. Direction C: quality-aware orchestration (dynamic verification, adaptive iterations, quality-aware goodput)

| Criterion | Assessment |
|---|---|
| Existing evidence | **Exploratory only:** B05 agreement → accuracy (4 agreeing: 81.6%; ≤ 2: ≤ 54%); the revision round broke 8 and fixed 4 (p = 0.39). E1 power analysis: about 430 tasks are needed for 6.7 points. Only 120 tasks are prepared locally |
| Research gap | Quality-aware goodput (correct answers per second, or per joule) of **P/E/V multi-agent pipelines on a shared GPU**, where redundant samples are nearly free in latency (batch headroom) but not in energy or under load |
| Literature overlap | **High on the mechanism:** Adaptive-Consistency, ESC, ReASC, CASE (early stopping), Dynasor (compute allocation in serving) [SN]; Dyserve (accuracy jointly with latency) [RV]. Self-refine and self-correction failure modes [MEM] |
| Potential novelty | **Low–moderate.** Possible angle: the systems price of quality signals (agreement is free when batched in isolation and costly under load), but that is again a D question |
| Practical value | High: quality is what users pay for |
| Implementation complexity | **Moderate–high:** a larger task set (≥ 500 tasks per arm), output-length variability, multiple seeds at T > 0, a careful evaluator (QA EM/F1 is noisy) |
| GPU-h estimate | 25–40 GPU-h for a powered study (≥ 4 arms × ≥ 500 tasks × 2–3 seeds) |
| Publication contribution | Competitive area; needs a distinctive systems angle to stand alone |

## 4. Direction D: multi-session, multi-topology resource sharing (heterogeneous topologies sharing one GPU; topology-aware admission and scheduling)

| Criterion | Assessment |
|---|---|
| Existing evidence | **The strongest link across all four experiments.** E1.6 measures batch headroom in isolation (s(8) = 1.05). E1.5 shows decode contention binds before KV, and that ITL already rises 67% at about 7 running requests when prefills interleave [post hoc]. E1.5 H1 gives the footprint model of the cliff. E1.6 gives per-topology demand and footprint |
| Research gap | **Where does intra-workflow parallelism stop paying as inter-workflow load rises, and can it be predicted from single-session measurements plus a contention model?** Also: does matched work across topologies stay matched under contention; does partitioned context become better under KV pressure (the sign flip in `cross_experiment_findings.md` §1); does a workflow-count limit mis-count fan-out-heavy load? |
| Literature overlap | **Moderate–high.** MASSys shows topology rank inversion under KV pressure (H200, natural workflows) [RV]. MAServeBench covers multi-session multi-topology (natural, no width sweep) [RV]. InfraMind adapts the graph to load [RV]. Basin, MARS, CONCUR cover admission [PR] |
| Potential novelty | **Moderate.** Not found in the papers read: (i) matched-work topology comparison under controlled concurrent load; (ii) a cost-model prediction of the fan-out crossover validated against measurement; (iii) width × sessions as one control knob on a commodity GPU. Contribution type: quantitative, predictive characterization plus a simple policy, not a new mechanism |
| Practical value | High: every agent framework on a shared GPU faces "fan out or admit more" |
| Implementation complexity | **Low–moderate.** Reuses the E1.6 topology runner, the E1.5 closed and open-loop drivers, the samplers and the ledger. New pieces: mixed-topology cohorts and a width policy |
| GPU-h estimate | 15–25 GPU-h (see `next_stage_recommendation.md`) |
| Infrastructure | Existing gpu-node-1, S-orig; no server restart needed for the core |
| Publication contribution | Workshop paper on its own; together with E1.6 it is the core of a short conference or characterization-track paper |

## 5. Direction E: application-level black-box orchestration (workload and capacity uncertainty, no internal telemetry)

| Criterion | Assessment |
|---|---|
| Existing evidence | **Strong but partly negative:** E1.5 H4 (black-box keeps 98%); E1.5s H1 (fixed budgets mis-fit shapes in both directions). The designed P2 (2 × 2 information-regime factorial under within-run shift) is **deferred by the owner** |
| Research gap | Controlled information-regime factorial under within-run shift: not found in the papers read ([PR] `docs/e1_5s/literature_review.md` §6). Also untested: a cost-model-weighted budget (`cross_experiment_findings.md` §4) |
| Literature overlap | **Moderate.** Cap-and-Track (refusal-only, not agentic), Scheduling the Unschedulable, CONCUR, P-PAS, HEAR [PR]. The unread MLForSys'26 bottleneck-shift paper is a residual risk |
| Potential novelty | Moderate, empirical; the likely answer ("client signals suffice") is a useful but modest negative result |
| Practical value | **High** for managed inference APIs, where internal telemetry is unavailable |
| Implementation complexity | Low–moderate: the P2 protocol, controllers and manifests are designed |
| GPU-h estimate | 38–42 GPU-h for P2 as designed (`docs/e1_5s/gate_report.md`). A CPU-only offline screen of a cost-model budget on existing E1.5s traces needs 0 GPU-h |
| Publication contribution | With E1.5 and E1.5s P1, a coherent admission-control paper |
| **Authorization** | **E1.5s P2 is deferred by the owner and must not be resumed** without a new decision |

## 6. Summary matrix

| | A multi-GPU | B topology selection | C quality-aware | D multi-session × topology | E black-box |
|---|---|---|---|---|---|
| Evidence in hand | none | strong (1 session) | weak (X) | **strong (E1.5 + E1.6)** | strong |
| Literature overlap | high | high | high | moderate–high | moderate |
| Novelty potential | low–mod | low alone | low–mod | **moderate** | moderate |
| Practical value | mod | high | high | **high** | high |
| Complexity | high | low | mod–high | **low–mod** | low–mod |
| GPU-h | 30–50 (×2) | 5–8 | 25–40 | **15–25** | 38–42 |
| Authorization status | not authorized | needs approval | needs approval | needs approval | P2 deferred |
