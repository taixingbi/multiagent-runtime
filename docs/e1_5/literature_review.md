# E1.5 B00: Literature Review and Novelty Boundary

Compiled 2026-12-04 18:10–18:25 ET. This review extends `docs/e1_literature_review.md`, which covers paged KV, APC, RadixAttention, tiered KV, CacheBlend, Parrot, Autellix, KVFlow, TokenCake, PBKV, CacheScout and KVCOMM; those entries are not repeated. Tags:

- **[ABS]**: the claim was checked against the paper's own arXiv abstract page on 2026-12-04 (title, authors, versions and Comments field).
- **[DOC]**: from official vLLM documentation.
- **[SRC]**: read in the installed vLLM 0.17.1 source on gpu-node-1.

No full texts were read. Every number is the authors' own, on their hardware.

## 1. Preemption and recomputation

| Work | Source | Mechanism | Authors' headline |
|---|---|---|---|
| vLLM V1 scheduler | arch overview, latest docs (page dated 29 Oct 2026) [DOC] | Token-budget scheduler with no separate prefill/decode phases. "When the KV cache is exhausted, the last-admitted running request is preempted." Its blocks are freed, it returns to the front of the waiting queue (FCFS), and "when re-admitted, it is recomputed rather than swapped back". "Prefix caching … can restore part of its progress immediately." | — |
| vLLM 0.17.1 block pool | `v1/core/block_pool.py` [SRC] | A cached, free block is evicted when a new block is needed (`_maybe_evict_cached_block`). With `--kv-events-config` it emits `BlockRemoved(block_hashes)`. `BlockStored` carries token IDs and the parent hash. `--kv-cache-metrics` enables residency histograms (lifetime, idle-before-evict, reuse gap), sampling 1% of blocks by default | — |
| Sarathi-Serve | Agrawal et al., arXiv 2403.02310, v3 Jun 2024 [ABS] | Chunked prefill and stall-free batching | 2.6× serving capacity (Mistral-7B, one A100) vs vLLM |
| InferCept | Abhyankar et al., arXiv 2402.01869, v2 May 2024 [ABS] | Choose among preserve, discard and swap for the KV of paused (intercepted) requests | recomputation "accounts for 37-40% of total model forwarding time"; 1.6–2× throughput |
| Llumnix | Sun et al., arXiv 2406.03243, OSDI '24 [ABS] | Live migration of requests and KV across instances (multi-instance) | tail latency improved by an order of magnitude |

## 2. Capacity, overload and admission control

| Work | Source | Mechanism | Authors' headline |
|---|---|---|---|
| Fluid-guided scheduling (WAIT / Nested WAIT) | Ao et al., arXiv 2504.11320, v4 Jun 2026 [ABS] | Fluid model of batch composition and memory; threshold admission for known and unknown output lengths | larger stable range (Vidur simulation); no speedup numbers |
| Service-Induced Congestion | Ao et al., arXiv 2606.15555, v3 Oct 2026 [ABS] | Dynamical model of KV growth, admission and eviction. For homogeneous workloads the eviction-free equilibrium is unstable, leading to a worst-case limit cycle | "throughput losses as large as 50%" |
| Mooncake | Qin et al., arXiv 2407.00079 (in E1 review) [ABS] | Prediction-based early rejection under overload | — |
| QLM | Patke et al., arXiv 2407.00047, SoCC '24 [ABS] | Global queue ordered by estimated request waiting time; eviction and pulling | SLO attainment +40–90% |
| When Cache Pressure Becomes a Trap (Basin) | Lu et al., arXiv 2611.02543, v1 2 Nov 2026 [ABS] | Metastable failure in agent serving: cache misses add recompute and delay session departure. Basin uses session priority, predicted peak-context reservation against an adaptive admission budget, and load shedding | a 10-minute surge cut goodput ≈88% for an hour (SGLang, PD-disaggregated); 1.20–1.70× Continuum's goodput |
| MARS | Wang et al., arXiv 2604.26963, v3 Nov 2026 [ABS] | **Admission controller outside the engine:** root-workflow selection from prefix-footprint estimates and live KV availability, plus an in-engine agent-centric scheduler | 1.59–7.56× mean E2E latency speedup |

## 3. Workflow- and agent-aware retention and scheduling (additions to E1's review)

| Work | Source | Mechanism | Authors' headline |
|---|---|---|---|
| Continuum | Li et al., arXiv 2511.02230, v7 Sep 2026 [ABS] | Pins a tool-calling request's KV for a TTL set by reload cost and eviction-induced queueing; program-level FCFS; on vLLM | average JCT improved by over 8× |
| Pythia | Yu et al., arXiv 2604.25899, v2 May 2026 [ABS] | Workflow semantics exposed to the serving layer; production traces show low hit rates and long-context contention | no numbers in the abstract |
| Teola / Ayo | Tan et al., arXiv 2407.00326, ASPLOS '25 [ABS] | Primitive-level dataflow graph orchestration | up to 2.09× |

## 4. Fairness and isolation

| Work | Source | Mechanism | Authors' headline |
|---|---|---|---|
| VTC | Sheng et al., arXiv 2401.00588, v2 Jun 2024 [ABS] | Virtual token counter; work-conserving fair scheduling | 2× tight bound on service difference |

## 5. Black-box and predictive scheduling

| Work | Source | Mechanism | Authors' headline |
|---|---|---|---|
| Learning to rank | Fu et al., arXiv 2408.15792 [ABS] | Rank output lengths to approximate SJF | 2.8× lower latency (chatbot) |
| Scheduling the Unschedulable | Yuan et al., arXiv 2604.06970, v1 Apr 2026 [ABS] | **Client-side** scheduling against a black-box API: adaptive DRR, ordering, admit/defer/reject | 100% completion under congestion (mostly on a mock provider) |

## 6. Novelty boundary for E1.5

These are **prior art**, and E1.5 makes no claim to them:

- that KV exhaustion under continuous batching can collapse throughput: Service-Induced Congestion, Basin, MARS, InferCept;
- recompute-based preemption (vLLM docs);
- admission control using KV availability and prefix footprint, including outside the engine (MARS, Basin, WAIT);
- KV retention for dependent agent calls (Continuum TTL, KVFlow, InferCept);
- client-side black-box scheduling (Scheduling the Unschedulable);
- fair scheduling (VTC).

In particular, the B05 scheduler RQ3 asks for, a workflow-aware predictive admission controller, is **close to MARS's external admission controller and Basin's predicted-peak reservation**. E1.5 treats it as a re-implementation and evaluation of a known idea, in the setting below. It is not a new mechanism.

**What E1.5 can contribute** (to be checked against full texts before any claim is made):

1. **Directly measured mechanism on stock vLLM V1 with a single commodity GPU.** The pool is 24 GB, 74.6 k tokens. The evidence is per-block `BlockRemoved` events joined to workflow dependency edges. The papers above use datacenter GPUs, SGLang or modified engines, or simulation.
2. **An observability ladder evaluated on the same workload:** white-box, black-box, and application-aware black-box, with leakage prevention enforced in code. MARS is white-box (live KV); Scheduling the Unschedulable is black-box but not agent-dependency-aware. Whether any paper already compares these information levels for multi-agent admission is **not yet established**, because only abstracts were read. B07 must re-check this before any claim.
3. **Negative and boundary results:** where workflow information does *not* help beyond request-level signals (RQ2), and where a strong conventional baseline (token-budget or adaptive concurrency) matches it.

**Rule.** The final report states contributions as measurements and comparisons in this setting. No novelty claim is made unless a full-text check of MARS, Basin, Continuum and Scheduling the Unschedulable shows the specific comparison is absent.
