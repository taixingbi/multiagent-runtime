# E1.7-Prefix Literature and Implementation Review

Written 2026-12-07, before the pilot data was analysed.

**Depth tags:**
- **[V]**: original text read verbatim (abstract page and/or the relevant sections).
- **[A]**: abstract page only.
- **[S]**: a model-written summary of the unread part of a page; unverified.
- **[SRC]**: the installed vLLM 0.17.1 source on gpu-node-1, read-only.
- **[DATA]**: measured in this repository.

**No novelty is claimed.**

## 1. vLLM 0.17.1 (installed): does it already deduplicate a shared prefix across simultaneous requests?

| Evidence | Tag | Content |
|---|---|---|
| `vllm/v1/core/kv_cache_manager.py::allocate_slots` | [SRC] | After allocating a request's new blocks, it calls `self.coordinator.cache_blocks(request, num_tokens_to_cache)` with `num_tokens_to_cache = min(total_computed_tokens + num_new_tokens, request.num_tokens)`. Full blocks are therefore registered in the prefix cache when they are **scheduled**, before the forward pass computes them |
| `vllm/v1/core/sched/scheduler.py` (waiting-queue loop, about l. 600) | [SRC] | For each new request with `num_computed_tokens == 0`, it calls `kv_cache_manager.get_computed_blocks(request)` → `find_longest_cache_hit(block_hashes, num_tokens − 1)`. There is no check that a hit block has finished computing |
| `get_computed_blocks` | [SRC] | "When all tokens hit the cache, we must recompute the last token to obtain logits", so the hit length is capped at `prompt_len − 1`, block-aligned |
| vLLM design doc, Automatic Prefix Caching (docs.vllm.ai/en/latest/design/prefix_caching.html) | [V] | "If an allocated block is already full of tokens, we immediately add it to the cache block, so that the block can be reused by other requests in the same batch." Also: "We only cache full blocks." |
| E1.6 B04 T2k4 with the P0 layout (Executor prefix cold) | [DATA] | Branch 0: 0 cached tokens. Branches 1–3, submitted 0.4–8 ms later: 1,472 of 1,502 tokens cached |
| E1.7-Prefix V01 (validation run) | [DATA] | Server `prompt_tokens_by_source[local_compute]` is identical for strategies A, B, C and D (2,909 / 2,888 tokens per execution), and 3,024 tokens higher when sharing is disabled per branch with `cache_salt` (X) |

**Reading (tier I, from source and docs; the pilot measures the consequence).**
- When k requests sharing a cold prefix reach the scheduler together, the first one allocates and registers the prefix blocks.
- The later ones, scheduled in the same step, hit those blocks and schedule only their suffix tokens. Within a layer, the attention kernel writes all scheduled tokens' K/V before attending, so the suffix tokens read the prefix K/V computed in the same forward pass.
- Requests arriving one or more steps later hit blocks that are already computed.
- **The installed vLLM already deduplicates the cold shared prefix of simultaneously submitted requests,** at 16-token block granularity, minus at most one partial block.

## 2. SGLang RadixAttention and the fork primitive

| Work | Tag | Content |
|---|---|---|
| SGLang (Zheng et al., arXiv 2312.07104 v2, Jun 2024) | [V] §1–3 | "SGLang programs can chain multiple generation calls and create parallel copies with the "fork" primitive." "During the execution of the fork primitive, the frontend sends the prefix first as a hint, ensuring the prefix is correctly inserted into the tree. It then sends the remaining prompts." Cache-aware scheduling: "prioritize requests with longer matched prefixes instead of using a first-come, first-served schedule", "longest-shared-prefix-first order" |
| | [S] App. A.3 | "the KV cache associated with each edge e will be computed only once" (a radix-tree property) |

- SGLang's fork **already does what strategy C does**: it sends the shared prefix first, then the branches.
- The paper does not say whether branches wait for the prefix to finish, or measure the cost of that hint on its own.
- Strategy C is therefore a re-implementation of a known frontend technique on vLLM's OpenAI API, not a new mechanism.

## 3. Workflow-aware prefix caching

| Work | Tag | Mechanism | Relevance |
|---|---|---|---|
| KVFlow (arXiv 2507.07400, Jul 2025; on SGLang v0.4.4) | [V] abstract, §1–4.1 | "abstracts the agent execution schedule as an Agent Step Graph and assigns each agent a steps-to-execution value"; "fine-grained eviction policy at the KV node level"; "proactively loads required tensors from CPU to GPU in background threads"; "if a request's prefix cache is still in the loading process, the scheduler temporarily skips it" | Addresses **retention and prefetch** of already computed prefixes across agent steps. No mechanism found for concurrent cold-prefix prefill among parallel agents. Its high-concurrency experiments use workflows "assumed to be non-interacting and non-sharing" |
| Parrot (OSDI '24, arXiv 2405.19888) | [PR] (E1.6 review, snippet) | Application DAG exposed to the server (semantic variables); shared-prefix-aware scheduling across requests | Related application-level prefix exposure; not re-read here |
| Preble (arXiv 2407.00023) | [PR] (review snippet) | Prompt-sharing-aware distributed scheduling across GPUs | Multi-GPU; outside this pilot |
| "FlashAgents" | arXiv full-text search on 2026-12-07: "Sorry, your query for all: FlashAgents produced no results." | — | **Not found.** Spelling variants were not tried, so no claim is made about it |

## 4. Shared-prefix attention kernels (a different problem)

| Work | Tag | What it optimizes |
|---|---|---|
| Hydragen (arXiv 2402.05099) | [A] | "computes attention over the shared prefix and unique suffixes separately"; "reducing redundant memory reads" (decode-time attention over a shared prefix) |
| ChunkAttention (arXiv 2402.15220, ACL 2024) | [A] | KV tensors shared in memory plus a two-phase partition attention kernel |
| FlashInfer (arXiv 2501.01005, MLSys 2025) | [A] | Block-sparse and composable formats; "13-17% speedup for LLM serving with parallel generation" |

These reduce **decode-time memory traffic** over a shared prefix. They do not deduplicate prefill, and none claims to prefill the prefix once before the branches. They are out of scope (no engine changes) and noted only to separate the two problems.

## 5. Implications for the pilot

1. **What vLLM already does.** If the source reading is right, the default (A) already computes the cold shared prefix once. B and C can then only add latency (B: one TTFT of waiting; C: tokenize + warm-up round trip on the critical path), and D can only win by excluding that work. The pilot measures this rather than assuming it. X makes the counterfactual visible.
2. **What could still differ:**
   - the block-granularity remainder (≤ 15 tokens per branch);
   - prefixes longer than the chunked-prefill budget (2,048 tokens per step), where the first request's prefix spans several steps;
   - branches that arrive staggered by more than one step.

   The matrix covers L = 2,048 for the second case.
3. **Novelty.** Prefix-first submission is SGLang's documented fork behavior, and same-batch block reuse is vLLM's documented APC behavior. A positive pilot result would be a measurement on one stack, not a new mechanism. A negative one closes the direction.

## Sources

- https://docs.vllm.ai/en/latest/design/prefix_caching.html
- https://arxiv.org/abs/2312.07104 · https://arxiv.org/html/2312.07104
- https://arxiv.org/abs/2507.07400 · https://arxiv.org/html/2507.07400
- https://arxiv.org/search/?query=FlashAgents&searchtype=all
- https://arxiv.org/abs/2402.05099 · https://arxiv.org/abs/2402.15220 · https://arxiv.org/abs/2501.01005
- Installed source: `vllm/v1/core/kv_cache_manager.py`, `vllm/v1/core/sched/scheduler.py` (vLLM 0.17.1, gpu-node-1)
