# E1.6 Literature Review (P0, 2026-12-07)

Reading-depth tags:
- **[READ]**: full text read verbatim for the parts cited.
- **[PART]**: some sections read verbatim, the rest via a model-written summary (marked "unverified").
- **[SNIP]**: search snippets or abstract only.
- **[MEM]**: prior knowledge, not re-checked in this review; do not cite numbers from it without reading.

No novelty claim below goes beyond what the tags support.

## 1. Closest: topology-level studies of agent serving

| Work | Depth | What it does | Overlap with E1.6 | Difference |
|---|---|---|---|---|
| **MAServeBench** (Qiu et al., Peking University; arXiv 2610.40293 v2, Oct 2026) | [PART]: §1–6.2 and App. G verbatim; App. A–F and §6.3–6.7 only by summary | Templates Spawn, Fork–Join, Refinement Loop, Debate and compositions; vLLM on A800, RTX PRO 5000 and Ascend; Qwen3.5-9B. "Legal ordering reduces scheduled width and raises root latency by 26–54%" (§6.2). "Loop slows to 1.83× separate mean root latency, while Sequence falls to 0.53×" (App. G.3, mixed cohorts) | **High** on vocabulary and topology set: fork-join and loop as templates, root latency, KV occupancy | **Multi-session**: 32–128 users, or 64 roots per cohort. Natural workflows; work is not matched across topologies, except a fixed-trace barrier ablation. Fan-out varied only in one GPT Researcher case (width 9 → 3). Loop iteration count not swept. Quality checked only against reference implementations, not across topologies. Prefix-cache hit rate not a reported metric (caching is on/off only) |
| **AgentSysBench**, "From LLM Inference to Agentic Workloads" (Chang et al., HKUST/Alibaba/ByteDance; arXiv 2608.15127 v1) | [PART]: verbatim to §3 | 10 agentic apps; "the dominant component shifts across requests, models, tools, and deployments" | Medium: per-request bottleneck shifts | No controlled topology variable; no matched work; focus on non-LLM components |
| **Architectural Implications of Agentic AI Workflows** (Yang, Liu, Stojkovic, Zhang; UT Austin / Azure; arXiv 2608.04458 v1) | [READ]: §I–VI | Sequential (SWE-Agent, Trae) vs parallel (CORAL) frameworks on 8×A100, one vLLM per role, 1–32 concurrent tasks. "GPU SM activity stays below 55%" | Medium: sequential vs parallel, stranded GPU capacity | Compares whole frameworks, not structures. No matched work, no width or iteration sweeps, no quality. Multi-task concurrency |

## 2. Parallel decomposition of one request or program on one GPU

| Work | Depth | Relevance |
|---|---|---|
| **Skeleton-of-Thought** (Ning et al., ICLR 2024; arXiv 2307.15337) | [SNIP] | **Establishes H1's mechanism**: a skeleton, then points expanded in parallel. On a local GPU, batched decoding keeps per-token latency nearly flat as batch grows. Single answer with no verifier; quality is a central concern. E1.6's H1/H2 must be framed as quantifying this mechanism inside a P/E/V pipeline, not as discovering it |
| **LLMCompiler** (Kim et al., ICML 2024; arXiv 2312.04511) | [SNIP] | Planner + parallel function calls; "latency speedup of up to 3.7×" vs ReAct. Parallel *tool* calls, API models |
| **Parrot** (Lin et al., OSDI 2024; arXiv 2405.19888) | [SNIP] | Application DAG exposed to the server (semantic variables); speedups come from scheduling across requests. Serving-system design, not a topology characterization |
| **Sutradhara** (arXiv 2601.12967) | [SNIP] | "Sequential orchestration leaves intra-request parallelism unused"; tool-based agents |
| **TAPER** (Gandhi et al., Stanford / NVIDIA) | [SNIP]; the PDF URL returned 404 | Intra-request branch parallelism sharing the prefix KV; its cost to other requests is treated as admission control. Unverified; not cited for claims |
| vLLM × AgentX blog (2026-09-08) | [SNIP] | Subagents fork from the parent context or start fresh; prefix-cache hit > 96% on their trace. Relevant to RQ5 (shared vs fresh context) |

## 3. Topology as an accuracy / token-cost design problem (no runtime measurement)

| Work | Depth | Relevance |
|---|---|---|
| AgentPrune (arXiv 2410.02506, ICLR 2025), G-Designer (arXiv 2410.11782), ARG-Designer and follow-ups (arXiv 2608.20099, 2608.12921) | [SNIP] | Communication-topology search and pruning to cut **token cost** at equal accuracy. They count tokens, not GPU time, critical path or cache reuse |
| Self-consistency, Self-Refine, Reflexion, multi-agent debate | [MEM] | The accuracy rationale for redundant fan-out (T2r) and loops (T3). Their systems cost on a shared GPU is not their subject |

## 4. Loop and cache behaviour

| Work | Depth | Relevance |
|---|---|---|
| PASTE (arXiv 2603.18897) | [SNIP] | Hides tool latency in model/tool loops; tools are out of E1.6 scope |
| MORTIS (arXiv 2611.08638), arXiv 2605.26289 | [SNIP] | APC and RadixAttention were designed for shared system prompts, not one agent's incrementally growing context; thrashing costs. Relevant to H5. E1 already showed that layout decides reuse |
| E1 (this repo) | [READ] | P3 append-only gives the highest reuse; decode is 76–88% of request time; W3 shows batch headroom (decode +21% at 3 concurrent agents) |

## 5. What remains open (input to `novelty_analysis` in the gate report)

No work found isolates **workflow structure from workload size** for a **single session on one GPU**. That means:
- matched total output and documents;
- sweeping fan-out width and loop iterations;
- decomposing latency into a critical path, an Amdahl serial share and an effective decode batch;
- measuring prefix reuse per topology and layout;
- a natural-workflow and quality cross-check.

MAServeBench is the nearest neighbour; it is multi-tenant and natural-workflow. Skeleton-of-Thought already establishes the batching mechanism behind parallel speedup.

**Expected novelty is therefore modest and quantitative:** break-even points, the size of the loop penalty, the layout dependence of loop reuse, and the fact that parallel topologies trade latency for little efficiency. It is not a new mechanism. This should be stated plainly in any write-up.

**Caveats:**
- several entries are snippet-level;
- MAServeBench's middle sections were read only by summary;
- the TAPER PDF could not be fetched;
- proceedings of SOSP / OSDI / MLSys 2026 were not searched systematically.

## Sources

- https://arxiv.org/abs/2610.40293 · https://arxiv.org/html/2610.40293
- https://arxiv.org/abs/2608.15127
- https://arxiv.org/html/2608.04458
- https://arxiv.org/abs/2307.15337
- https://arxiv.org/abs/2312.04511
- https://arxiv.org/abs/2405.19888 · https://www.usenix.org/conference/osdi24/presentation/lin-chaofan
- https://arxiv.org/html/2601.12967v1
- https://mast.stanford.edu/pubs/taper/paper.pdf (404 at access)
- https://vllm.ai/blog/2026-09-08-vllm-agentx
- https://arxiv.org/abs/2410.02506 · https://arxiv.org/pdf/2410.11782 · https://arxiv.org/pdf/2608.20099 · https://arxiv.org/pdf/2608.12921
- https://arxiv.org/html/2603.18897v3 · https://arxiv.org/pdf/2611.08638 · https://arxiv.org/pdf/2605.26289
- https://arxiv.org/pdf/2604.15186 (Scepsy) · https://arxiv.org/pdf/2609.03335 (heterogeneous-GPU orchestration): both cluster-scale, [SNIP]
