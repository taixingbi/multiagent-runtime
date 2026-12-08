# E2 — Literature Review: Workflow Placement Across Model Replicas

2026-12-08, E2-P0. CPU only.

**Verification tiers.**
- **[ABS]**: the title, authors, venue and core claim were checked against the paper's arXiv abstract page or official proceedings page on 2026-12-08. Full texts were not read; reported numbers are the authors' own.
- **[DOC]**: project documentation.
- **[SEC]**: known only through a secondary description, and labelled as such.
- **[PRIOR]**: earlier Platform 3 reviews (E1, E1.5, E1.6, E1.7-Prefix, E1.8-Context), which this review does not repeat.

**Naming note.** Preble's core algorithm is also called "E2" (Exploitation + Exploration). It is unrelated to this experiment's number.

## 1. What already exists, by mechanism

### 1.1 Cache-aware routing across data-parallel replicas (closest overlap with "affinity vs distribution")

| Work | Mechanism | Unit | Overlap with E2 |
|---|---|---|---|
| **Preble** (Srivatsa et al., arXiv 2407.00023, ICLR 2025) [ABS] | Global scheduler sends a request to the GPU holding its longest cached prefix ("exploitation"). Under load imbalance it explores other GPUs, and it can replicate hot prefixes. Per-GPU iteration scheduler. Reported 1.5–14.5× mean latency gains over SGLang/vLLM on 5 workloads | request | **High** for the locality-vs-load trade-off. It is a multi-tenant throughput setting, not a single workflow's critical path |
| **SGLang router, cache-aware policy** (SGLang v0.4, Dec 2024) [DOC] | Approximate radix tree per worker built from routing history. Routes to the best prefix match above a threshold, else to the least-loaded tree. Switches to shortest-queue when load gaps exceed absolute and relative thresholds. Reported up to 1.9× throughput and 3.8× hit rate vs round-robin | request | **High** for the routing mechanism. It is workflow-agnostic |
| **llm-d precise prefix-cache-aware routing** [DOC] | vLLM pods publish KV events over ZMQ; the router indexes block keys → pods and scores pods by longest cached prefix plus queue depth | request | High (mechanism); workflow-agnostic |
| **vLLM Production Stack / vLLM Router** [DOC] | Round-robin, session-ID affinity, consistent hashing on a routing key; prefix-aware routing in some versions | request / session | Session affinity = our B1 at the session level |
| **NVIDIA Dynamo KV router** [DOC] | KV-event-driven overlap score weighed against load | request | Same family |
| **Llumnix** (Sun et al., OSDI 2024) [ABS] | Runtime rescheduling of requests across instances, with live migration of KV state (pre-copy) | request | The KV-transfer alternative to recompute, which E2 excludes |

**Reading.**
- "Route to where the prefix is cached unless that GPU is overloaded" is established, deployed practice.
- E2 cannot claim cache-aware routing as new.
- What these systems do **not** model is the dependency structure inside one workflow: whether two requests are on each other's critical path, or whether a parallel stage can use a second GPU at all.

### 1.2 Workflow- and program-aware serving

| Work | Mechanism | Overlap |
|---|---|---|
| **Parrot** (Lin et al., OSDI 2024) [ABS] | "Semantic Variables" expose an application's request DAG to the service. Data-flow analysis drives scheduling across a cluster of engines. Up to 11.7× speedup / 12× throughput reported | DAG-aware placement across engines exists |
| **Autellix** (Luo et al., arXiv 2502.13965; NSDI 2026 as "Agentix") [ABS] | Program-level scheduling: PLAS for single-threaded programs, ATLAS for DAG programs, using cumulative service time. Includes a **locality-aware load balancer** across engines. 4–15× throughput at equal latency vs vLLM reported | Program-level locality-aware load balancing exists. Its focus is multi-program head-of-line blocking |
| **Teola / Ayo** (Tan et al., arXiv 2407.00326) [ABS] | Primitive-level dataflow graph per query. Graph optimizer plus two-tier scheduler; up to 2.09× | Intra-query parallelism and pipelining; single-engine focus |
| **SAGA** (Guo, Wu, Yiu, arXiv 2605.00528, HPDC 2026) [ABS] | Workflow-atomic scheduling: Agent Execution Graphs predict KV reuse, session-affinity batching **with work stealing**, Agent Fair Share. 1.64× task-completion-time reduction vs vLLM 0.15.1 with prefix caching and affinity routing on 64 GPUs; ≈ 30% lower peak throughput than throughput-optimal batching (authors' figures) | **Highest overlap**: affinity first, steal work under imbalance. Multi-tenant cluster scale |
| **TOPAS** (arXiv 2608.25523) [ABS] | Workflow-aware prefix-state scheduling. Joint residency and admission under a shared KV budget; locality-first ordering can starve downstream stages | Single A100. The locality-vs-progress tension in one GPU's memory, not across replicas |
| **TokenCake** (Bian et al., arXiv 2510.18586) [ABS] | Agent-aware spatial (critical-path KV reservation) and temporal (offload during tool calls) scheduling. Extends to multi-GPU with per-device pools. ≥ 47% end-to-end latency reduction vs vLLM reported | Critical-path awareness; memory-pressure regime |
| **KVFlow** (Pan et al., arXiv 2507.07400, NeurIPS 2025) [ABS] | Agent Step Graph, steps-to-execution eviction, prefetch | Single-engine cache retention (E1.5 territory) [PRIOR] |
| **Latency-Aware Orchestration for Multi-Agent LLM Workflows on Heterogeneous GPUs** (arXiv 2609.03335) [ABS: conclusion text only] | Prediction-guided runtime: a Predictor of device costs, a Constructor of fusion and model-lifecycle alternatives, a Scheduler | Placement on heterogeneous GPUs; abstract not retrieved, details unverified |
| **Talaria** (arXiv 2607.17181) [ABS title + abstract; metrics SEC] | Session-aware placement and admission across serverless instances; weighs model residency, KV locality and instance pressure | Session-level affinity across instances |
| Scepsy (arXiv 2604.15186), WaSMa (IEEE), Kairos (arXiv 2508.06948) | Seen only as search results (titles and snippets) | Not relied on |

**Reading.**
- Workflow-aware placement across GPUs is an active 2025–2026 area.
- SAGA in particular already argues "affinity by default, steal under imbalance", and TokenCake/TOPAS already use critical-path information.
- All of them evaluate **multi-tenant** load, where a second GPU adds throughput capacity. None isolates the **single-session** question: does one workflow's own parallel stage gain from a second replica, net of the redundant prefill and extra GPU energy that distribution causes?

### 1.3 Classical scheduling theory E2 borrows from

| Work | Relevance |
|---|---|
| **HEFT / CPOP** (Topcuoglu, Hariri, Wu, IEEE TPDS 13(3):260–274, 2002) [ABS] | DAG list scheduling with communication costs. Upward rank, then earliest-finish-time placement. CPOP places critical-path tasks on one processor. **E2's B3 is a CPOP-like static rule**: the serial chain stays on the home GPU and only a parallel stage is split. Redundant prefill plays the role of the communication cost on a cross-processor edge |
| **LATE** (Zaharia et al., OSDI 2008) [ABS] | Speculative backup of the task with the longest estimated time to end. Applies to stragglers when the straggler is slow because of its machine |
| **Mantri** (Ananthanarayanan et al., OSDI 2010) [ABS] | Cause-aware outlier mitigation; it also names **workload imbalance** as an outlier cause, which duplication cannot fix |
| Dean & Ghemawat, MapReduce (OSDI 2004) [PRIOR general knowledge, not re-verified] | Backup tasks |

**Reading for E2.** In E2 a straggler executor is slow because it has more output tokens (workload imbalance), not because its machine is slow. By Mantri's taxonomy, neither re-placement nor duplication can shorten it: decode of one sequence is serial. E2 pre-registers this as H6.

### 1.4 Disaggregation and KV transfer (excluded, cited for scope)

- **DistServe** (Zhong et al., OSDI 2024) [ABS] puts prefill and decode on different GPUs (up to 4.48× more requests under SLO).
- **Mooncake** (Qin et al.; arXiv 2407.00079; journal version ACM 2025, DOI 10.1145/3773772) [ABS] builds a KV-centric disaggregated store.

Both move KV between GPUs. E2 has no KV transfer path (infrastructure report §2), so a token a replica lacks is recomputed. A future comparison of "recompute vs transfer" would build on these works.

## 2. Prior Platform 3 evidence that constrains E2 [PRIOR]

| Finding | Source | Consequence for E2 |
|---|---|---|
| Decode step at batch k barely slows on this GPU: s(2) = 1.000, s(4) = 1.017, s(8) = 1.053 | E1.6 deep analysis §1.1 | Splitting a balanced decode stage of k ≤ 8 branches across 2 GPUs can save **at most** s(k)/s(k/2) − 1 = 0–3.5% of that stage. This is the central prior |
| Prefill 0.18 ms/token, decode 20.1 ms/token (two orders of magnitude apart); cost model R² = 0.99996 | E1.6 | Redundant prefill is cheap in latency (≈ 0.18–0.37 s per 1–2k prefix) but real in GPU-seconds |
| Board power is flat at 297–312 W from batch 1 to 8 | E1.6 §1.3 | Running a stage on 2 GPUs roughly doubles power for a near-zero time gain, so **energy per workflow should rise** |
| vLLM shares cold prefixes among requests of the same batch | E1.7-Prefix | On each GPU the shared prefix is computed once per batch. Redundancy across replicas is therefore about one prefix per additional GPU touched, not one per request |
| A2 (instructions once, append-only history) is the context baseline | E1.8-Context | Used as the layout. Compression is not revisited |
| Multi-tenant batching gives 5.4× throughput from 1 to 16 workflows | E1 B07 | Where multi-GPU wins is a throughput question under load, which this single-session scope excludes. It is stated as a limitation |

## 3. Novelty assessment (cautious)

**Not novel and not claimed:**
- cache-aware or prefix-aware routing;
- session affinity;
- workflow DAG-aware scheduling;
- critical-path prioritisation;
- work stealing for imbalance;
- the idea that locality and load balance trade off.

**Possibly useful, characterization-level only:**
1. A single-session, controlled decomposition of a multi-agent workflow's wall time under placement into four parts: serial chain, parallel-stage decode slowdown s(b), per-GPU prefill (including redundant prefill), and network. Paired with **energy and GPU-seconds**, not only latency.
2. A crossover map that predicts when a second replica helps one workflow from two measurable quantities:
   - the parallel stage's per-branch unique prefill share;
   - the decode-slowdown slope s(k)/s(k/2).

   The planning model (`scripts/e2_budget.py`) predicts that only prefill-heavy decomposition (map-reduce over long, distinct inputs) gains materially (≈ 12–20%). Decode-bound stages should lose 1–5%.
3. An honest negative or bounded result is publishable as a workshop or characterization contribution if the crossover holds. It is **not** a systems contribution until a placement mechanism beats strong baselines; see the §9 gate in the protocol.

**Research risks:**
- **R1: the result may be obvious.** "Co-locate unless the stage is prefill-heavy" may be seen as following from the cost model. Mitigation: pre-register the predictions and report where they fail, in particular s(16) and the engine/version differences.
- **R2: scale.** Two consumer GPUs, a 7B model, single session. Cluster-scale systems (SAGA, Preble) operate where load, not one workflow, decides. Generalisation is explicitly bounded.
- **R3: replica mismatch** (infrastructure report §3). If H-A is not approved, results carry an engine covariate.
- **R4: overlap.** SAGA, TokenCake and TOPAS could each be argued to subsume a dynamic placement policy. The §9 future candidate would need a clearly different regime (single session, recompute-only replicas, energy objective) to be worth building.
