# E1.6 Research Plan: Single-GPU, Single-Session Multi-Agent Workflow Topology Characterization

Platform 3, `multiagent-runtime`. Opened by the research owner on 2026-12-07; P0 (CPU only) written the same day. E1.5s was closed at its P1 gate, and its P2 was deferred by the owner (`docs/e1_5s/decisions.md` E16-D15).

**Name note.** This E1.6 is a new phase. The study first called "E1.6" (2026-12-05) was renamed E1.5s. Commits before a79385a with the prefix `E1.6:`, and decision IDs `E16-Dxx`, belong to E1.5s. This phase uses decision IDs **`T16-Dxx`**, the commit prefix **`E1.6 (topology):`** and the node runner directory `~/e16topo_runner/`. See `docs/e1_5s/naming.md`.

## Why

E1 found three things:
- In a single P→E→V chain, decode is 76–88% of request time, and caching saves only prefill.
- The E1 code already contains a fork/join workload (W6). It was measured only for cache reuse, never for latency.
- E1's W3 showed that 3 concurrent agents on one context raise TTFT 2.3× but slow decode only 21%. The GPU has batch headroom that one sequential workflow does not use.

E1.5 and E1.5s studied many concurrent workflows (admission control). None of the three experiments asked how a **single** workflow's **structure** uses the GPU when it runs alone.

## Scope (owner brief)

| In | Out |
|---|---|
| One GPU (gpu-node-1, RTX 3090 24 GB), one session, one workflow at a time | cross-session contention, multi-GPU, Bedrock, adaptive admission, RL |
| Same model and engine as E1: Qwen2.5-7B-Instruct, vLLM 0.17.1, **S-orig** (APC on, max-model-len 4,096, 4,662 blocks = 74,592 tokens) | serving-flag changes; no server restart is planned |
| Parallel requests **within** the workflow (fan-out branches) | concurrent workflows |
| Topologies T1 sequential, T2 parallel, T3 loop; T4 hybrid only if the pilot justifies it | new model or engine |

## Research questions

- **RQ1:** How does topology affect end-to-end workflow latency?
- **RQ2:** How does intra-session parallelism affect GPU utilization, batching efficiency and KV pressure?
- **RQ3:** How does repeated agent execution affect prefix-cache reuse and cumulative token consumption?
- **RQ4:** Under matched computational work, which topology executes more efficiently?
- **RQ5:** How do shared and independent agent contexts interact with topology?

## Hypotheses (decision rules in `experimental_protocol.md` §5)

- **H1 (RQ1, RQ4).** Under matched work at a decode-heavy point, parallel fan-out (T2, k = 4) cuts end-to-end latency substantially versus T1. One workflow leaves the GPU's decode batch nearly empty, so k branches decode for close to the price of one. **Prediction: a T2k4/T1 latency ratio of ≈ 0.4–0.5.**
- **H2 (RQ1, RQ4).** The gain is bounded by the serial part (Amdahl), so it shrinks when executor decode is a smaller share of the work, and it saturates in k. Predictions:
  - at a decode-light point the T2k4/T1 ratio is ≥ 0.15 higher than at the decode-heavy point;
  - k = 8 gains less than half of k = 4's improvement over k = 2.
- **H3 (RQ4).** Under matched work, a loop (T3) is **slower** than T1: it splits the same decode into more serial calls, and each call re-reads a growing context. **Prediction: T3n2 and T3n3 are ≥ 1.05× T1, and the ratio increases with n.**
- **H4 (RQ2).** In one session KV memory never binds. **Prediction: peak KV usage < 50% in every condition.** Parallelism raises effective decode batch and decode tokens/s, so GPU busy time per workflow falls only modestly while latency falls a lot. Parallel topologies buy latency, not efficiency.
- **H5 (RQ3).** Loop reuse depends on layout and is partial; it is not automatic. Under P3 (append-only), loop requests reuse almost all earlier context. Under P0 (role first), a repeated same-role call reuses that role's earlier prompt but not the outputs generated since. Cumulative input tokens grow superlinearly in n under every layout. **Prediction: the cached fraction of T3 requests is higher under P3 than under P0 by ≥ 0.2.**
- **H6 (RQ5).** At the decode-heavy point, shared versus partitioned branch context changes latency by < 10%: duplicated shared documents are mostly prefix-cached, and prefill is a minor cost. Partitioning cuts branch input tokens about k-fold. Its latency effect appears only where prefill matters.

H1 and H2 restate a mechanism already shown for single-answer parallel decoding (Skeleton-of-Thought, `literature_review.md`). Here they are tested in an agent pipeline with planner and verifier stages, an aggregation cost and real roles. Their value is in the **quantities** (break-even, Amdahl bound, k saturation) and in the contrast with loops, not in the direction.

## Plan

| Phase | Blocks | Gate |
|---|---|---|
| P0 (CPU) | design, literature, topology implementation, mock tests, pilot design | **G-E1.6-P0: owner approval before any GPU run** |
| P1 (GPU) | B00: instrumentation validation + pilot (17 short runs) | G-E1.6-P1: freeze the work points and matrix from the pilot; report |
| P2 (GPU) | B01 matched-work comparison, B02 fan-out scaling, B03 loop scaling, B04 context sharing | G-E1.6-P2 |
| P3 (GPU, conditional) | B05 natural-workflow comparison on 120 real tasks, with quality | G-E1.6-Final |

The owner asked for a compact experiment first. The core matrix (B01–B04) is 63 runs; see `experimental_protocol.md` §8.
