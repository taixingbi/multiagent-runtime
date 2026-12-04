# E1 — Literature Review (B01)

Compiled 2026-12-04 ET. Every arXiv entry below was checked against its own abstract page on 2026-12-04, covering title, authors, submission history and the Comments field. Tags:

- **[ABS]** — the claim comes from the abstract only.
- **[DOC]** — the claim comes from official documentation.

No full texts were read for this block. Every quantitative claim is the authors' own, reported on their hardware, and none was reproduced here.

## 1. Memory management and prefix reuse (engine level)

| Work | Verified source | Mechanism | Headline (authors') |
|---|---|---|---|
| PagedAttention / vLLM | Kwon et al., arXiv 2309.06180, SOSP 2023 [ABS] | KV cache in fixed-size blocks with OS-style paging; near-zero fragmentation; sharing within and across requests | 2–4× throughput vs FasterTransformer/Orca at the same latency |
| vLLM Automatic Prefix Caching | vLLM design docs, "prefix_caching" (latest dev-preview page) [DOC] | Each full block is hashed over (parent hash, block tokens, extra hashes such as LoRA ID, multimodal hash, cache salt); default hash sha256. Only full blocks are cached. LRU free queue, with a freed request's tail blocks evicted first | — |
| SGLang / RadixAttention | Zheng et al., arXiv 2312.07104 (v2 Jun 2024) [ABS] | Radix tree of KV across requests; runtime + frontend language | up to 6.4× throughput |
| CachedAttention (AttentionStore) | Gao et al., arXiv 2403.19708, USENIX ATC 2024 [ABS] | Multi-turn KV saved to a host-memory/disk hierarchy; layer-wise preload; decoupled positional encoding | TTFT −87%, prefill throughput 7.8×, cost −70% (up to) |
| CacheBlend | Yao et al., arXiv 2405.16444 [ABS] | Reuses **non-prefix** chunk KV (RAG) with selective recomputation | TTFT 2.2–3.3×, throughput 2.8–5× |

## 2. Distributed and tiered KV systems

| Work | Verified source | Mechanism | Headline |
|---|---|---|---|
| Mooncake | Qin et al., arXiv 2407.00079 (v5 Oct 2026) [ABS] | Prefill/decode disaggregation and a KVCache pool on CPU DRAM and SSD; KV-centric scheduler; early rejection | up to 525% throughput (simulated); Kimi +75% requests |
| LMCache | Liu et al., arXiv 2510.09665 (v2 Dec 2025) [ABS] | KV layer outside the GPU, shared across vLLM/SGLang engines; connector and control API | up to 15× throughput with vLLM |
| Preble | Srivatsa et al., arXiv 2407.00023 [ABS] | Distributed prompt scheduling that co-optimizes KV reuse and load balance | 1.5–14.5× average latency, 2–10× p99 |

## 3. Application-, workflow- and agent-aware serving

| Work | Verified source | Mechanism | Headline |
|---|---|---|---|
| Parrot | Lin et al., arXiv 2405.19888, OSDI 2024 [ABS] | The "Semantic Variable" exposes inter-request dataflow to the service | "up to an order-of-magnitude" |
| Autellix | Luo et al., arXiv 2502.13965 [ABS] | Program-level scheduling of agent LLM calls (preemption and priority by program history) | 4–15× program throughput |
| KVFlow | Pan et al., arXiv 2507.07400 [ABS] | Agent Step Graph → steps-to-execution drives KV eviction; CPU→GPU prefetch | 1.83× single workflow, 2.19× concurrent (vs SGLang HiCache) |
| TokenCake | Bian et al., arXiv 2510.18586, EuroSys '27 (accepted, per Comments) [ABS] | Temporal offload of idle agents' KV during function calls; spatial memory partitioning | E2E latency −47.06% (up to), +16.9 pp GPU utilization |
| PBKV | Zheng et al., arXiv 2605.06472 [ABS] | Predicts future agent invocations for dynamic workflows; eviction and prefetch | 1.85× over LRU; 1.26× over KVFlow (static) |
| Policy-driven runtime layer (CacheScout) | Zhang et al., arXiv 2605.27744, APSys '26 [ABS] | Agent runtime layer between frameworks and engine (observe/score/predict/act) | +13 to +37 pp hit rate, 12–29% lower mean TTFT (preliminary) |
| CacheScout (full) | Zhang et al., arXiv 2608.14624 (v2 Nov 2026) [ABS] | Online-learned agent transitions guide eviction and prefetch, with no graph supplied | up to +38 pp hit rate, −78% mean TTFT vs vLLM |

## 4. Cross-agent KV sharing beyond exact prefixes

| Work | Verified source | Mechanism | Headline |
|---|---|---|---|
| KVCOMM | Ye et al., arXiv 2510.12872, NeurIPS 2025 [ABS] | Reuses overlapping-context KV under differing prefixes via an anchor pool of offset deviations | >70% reuse, up to 7.8×, TTFT ~430 → ~55 ms |
| RelayCaching | Geng et al., arXiv 2603.13289 [ABS] | Reuses the previous agent's **decode-phase** KV in the next agent's prefill; sparse recomputation | >80% reuse, TTFT up to 4.7× |
| TokenDance | Bian et al., arXiv 2604.03143 (under review) [ABS] | Collective KV sharing for All-Gather rounds; diff-aware block-sparse storage | 2.7× more concurrent agents than vLLM+APC; 17.5× less storage per agent |
| RebaseKV | Qin et al., arXiv 2611.35764 [ABS] | Optimistic decoding from a position-adjusted inherited cache while the exact prefill runs | first handoff token 2.95× faster (46 vs 135 ms) |

## 5. Engineering mechanisms vs open questions

**Established mechanisms**, not E1 contributions:

- paged KV allocation;
- hash-chained full-block prefix caching with LRU eviction (vLLM);
- radix-tree reuse (SGLang);
- tiered and offloaded KV (CachedAttention, Mooncake, LMCache);
- non-prefix and approximate reuse (CacheBlend, KVCOMM, RelayCaching, RebaseKV);
- workflow- or agent-aware eviction and prefetch (KVFlow, PBKV, CacheScout, TokenCake);
- program-level scheduling (Parrot, Autellix).

**What E1 can contribute.** E1 does not propose a mechanism. Its role is a *measurement baseline* on a commodity single GPU (24 GB, 7B, fp16, ~74.6k-token KV pool) using **stock** vLLM APC, answering:

1. How much token-identical prefix does a role-specialized Planner → Executor → Verifier chain actually share once the chat template and role instructions are applied?
2. How much does prompt organization alone (P0–P3) recover, and at what semantic cost?
3. At what concurrency and shared-context fraction does LRU eviction under a small pool start destroying reuse, and how far is LRU from an offline oracle on these traces?

Most papers above report gains relative to "vLLM with prefix caching" or LRU, generally on datacenter GPUs. A characterized, reproducible single-24 GB baseline, with a token-level reuse decomposition, is a modest but checkable addition. It is not a novelty claim; see `e1_research_gap_matrix.md`.

## 6. Verification notes

- The LMCache first author on arXiv is **Liu et al.**. An earlier search snippet said otherwise; the arXiv page is authoritative.
- CacheScout appears as two arXiv entries: an APSys '26 workshop paper (2605.27744) and a full paper (2608.14624). Their numbers differ, and both are reported as stated.
- Several entries are recent preprints without a peer-reviewed venue: RelayCaching, TokenDance, PBKV, RebaseKV, CacheScout full, LMCache, Autellix. Their claims are treated as unreviewed.
