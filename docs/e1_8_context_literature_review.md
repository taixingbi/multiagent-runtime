# E1.8-Context Literature and Implementation Review (P0)

Written 2026-12-07 (CPU only).

**Depth tags:**
- **[A]**: arXiv abstract page read verbatim (title, authors, dates and the quoted sentences checked).
- **[L]**: arXiv search listing only.
- **[SRC]**: repository or installed source code read.
- **[DATA]**: measured in this repository.
- **[MEM]**: background knowledge, not re-verified (no claim rests on it).

**No full texts were read.** Every number below is the authors' own abstract claim. **No novelty is claimed.**

## 1. Two different things called "compression"

| Level | What is reduced | Where it runs | Effect on prefix caching | In scope here? |
|---|---|---|---|---|
| **Prompt-level** (context compression, summarization, windowing, memory) | The *tokens sent* in later prompts | Orchestrator or client; a model call may produce the summary | Changes the prompt text, so the **prefix hash chain breaks** at the first changed token; everything after it must be prefilled again | **Yes:** the subject of E1.8 |
| **Engine-level** (KV eviction or compression: H2O, SnapKV, StreamingLLM, quantized KV) | The *KV entries kept* for a given prompt | Inside the attention and KV manager | Operates below the prompt and needs engine support | **No.** S-orig (vLLM 0.17.1, Qwen2.5-7B, full attention, `use_sliding_window` false in the model config [MEM]) exposes no such option, and engine changes are excluded |

## 2. Prompt-level compression

| Work | Tag | Mechanism (quoted) | Result (authors') |
|---|---|---|---|
| LLMLingua (Jiang et al., arXiv 2310.05736, EMNLP 2023) | [A] | "a coarse-to-fine prompt compression method that involves a budget controller" | "up to 20x compression with little performance loss" |
| LongLLMLingua (Jiang et al., arXiv 2310.06839, ACL 2024) | [A] | "prompt compression towards improving LLMs' perception of the key information" | "boosts performance by up to 21.4% with around 4x fewer tokens" (GPT-3.5-Turbo) |
| RECOMP (Xu et al., arXiv 2310.04408) | [A] | "compressing the retrieved documents into textual summaries prior to in-context integration" | "compression rate of as low as 6% with minimal loss in performance" |
| Gist tokens (Mu et al., arXiv 2304.08467, NeurIPS 2023) | [A] | "compress prompts into smaller sets of "gist" tokens which can be cached and reused" | "up to 26x compression … up to 40% FLOPs reductions, 4.2% wall time speedups" (needs training; out of scope) |

**Relevance.** These compress *documents or prompts* for a single call. E1.8 compresses the *interaction history* of a loop and keeps documents intact.

The gist-token result is a useful calibration: a 26× prompt compression produced only a 4.2% wall-time speedup. Prefill is cheap relative to decode, which matches E1's and E1.6's cost models.

## 3. Agent memory and context management

| Work | Tag | Mechanism (quoted) | Result (authors') |
|---|---|---|---|
| MemGPT (Packer et al., arXiv 2310.08560) | [A] | "virtual context management, a technique drawing inspiration from hierarchical memory systems" | Handles documents "that far exceed the underlying LLM's context window" (no numbers in the abstract) |
| Mem0 (Chhikara et al., arXiv 2504.19413) | [A] | "dynamically extracting, consolidating, and retrieving salient information from ongoing conversations" | "91% lower p95 latency and saves more than 90% token cost" (vs full context, per the abstract) |
| A-MEM (Xu et al., arXiv 2502.12110, NeurIPS 2025) | [A] | "When a new memory is added, we generate a comprehensive note containing multiple structured attributes" | No numbers in the abstract |
| **ACON** (Kang et al., arXiv 2510.00615 v3, ICML 2026) | [A] | "iteratively refines compression guidelines based on failure analysis of the agent" | "reduces peak token usage by 26-54% while improving task success over existing compression baselines" |
| **DMC-5** (Li et al., arXiv 2611.30412, 23 Nov 2026) | [A] | "allowing the compressor to reuse a stable historical prefix instead of recursively rewriting or recomputing prior context" | 78.0–85.0% compressor cache-hit rates (abstract) |
| **ReFold** (Su et al., arXiv 2610.07863, 6 Oct 2026) | [A] | States that predictive approaches "introduce runtime overhead, invalidate prefix caches, and permanently discard content"; proposes reversible inter-turn context folding | "up to 2.5x fewer tokens and halved KV-cache memory per session" (abstract) |
| Memory-centric compression survey (Gou et al., arXiv 2610.21165) | [L] | "reframes long-context compression as a memory-management problem for allocating inference-time resources" | — |

**Overlap.**
- **DMC-5 and ReFold already name the central tension of E1.8:** compression versus prefix-cache invalidation. DMC-5 designs the compressor to keep a stable cached prefix. ReFold argues that predictive compression invalidates prefix caches.
- **ACON and Mem0** optimize token usage and task success in long-horizon agents.
- **E1.8 is therefore a measurement on one commodity stack**, not a new method. Its possible contribution is narrow:
  - a cost-model-based, matched comparison of full history, windowing, periodic compression and threshold compression;
  - in the regime where the KV cache never binds (single session) and the hard limit is the context window;
  - with every compression call charged to the workflow.

## 4. Engine-level KV eviction and compression (context only)

| Work | Tag | Mechanism (quoted) | Result (authors') |
|---|---|---|---|
| StreamingLLM (Xiao et al., arXiv 2309.17453, ICLR 2024) | [A] | "keeping the KV of initial tokens will largely recover the performance of window attention" | "up to 22.2x speedup" vs sliding-window recomputation |
| H2O (Zhang et al., arXiv 2306.14048) | [A] | "a small portion of tokens contributes most of the value when computing attention scores" | Throughput up to 29× on OPT (abstract, paraphrased) |
| SnapKV (Li et al., arXiv 2404.14469) | [A] | "each attention head … consistently focuses on specific prompt attention features during generation" | "3.6x increase in generation speed and an 8.2x enhancement in memory efficiency" (16K inputs) |

These target long contexts (16K+) and KV memory pressure. In E1.8's regime (≤ 4,096 tokens, one session, KV peak ≤ 0.06 in E1.6) neither binds, which is a further reason they are out of scope.

## 5. Agent revision loops (accuracy side)

- Self-Refine, Reflexion and related verify-and-revise loops [MEM] motivate multi-round loops.
- In this repository, E1.6 B05 (exploratory, n = 120, one seed) found one revision round **fixed 4 answers and broke 8** (p = 0.39) [DATA]. Loops are not assumed to improve answers.

## 6. Existing implementation (inspected)

| Component | Tag | Behavior |
|---|---|---|
| `src/e16/prompts.py::build`, P3 layout | [SRC] | Append-only transcript: system COMMON; user = shared context + planner template; each earlier output is an assistant turn followed by the next role's **full MAFB template** as a user turn. **No truncation, windowing or summarization exists** |
| `src/e16/topology.py::_loop` / `_hybrid` | [SRC] | Fixed n rounds; each round appends `("executor", cand, REVISE_NOTE)` and `("verifier", ver)`. The final answer comes from the last round (`src/e16/answers.py`) |
| Context limit | [SRC] / [DATA] | max-model-len 4,096. E1.6 had to shrink documents to fit T3n3 (T16-D11); preflight P6 replays every prompt length before a run |

**Measured context cost on this stack** [DATA; post hoc on E1.6 ledgers]:
- **Growth per round (B03, P3, E = 256 / V = 64):** about 762 tokens per round. About 440 of these are re-sent role templates (executor about 180, verifier about 260 tokens), and 320 are outputs. The history stays cached, and the uncached tokens per call stay about 200–260.
- **Decode step vs context (2,220 isolated E1.6 requests):** 20.0 ms at about 1k tokens to 20.3 ms at about 3.5k. A linear fit gives **0.127 ms per 1,000 context tokens** (≈ 0.6% per 1k).
- **Cost model (E1.6 B00, R² = 0.99996):** 35 ms + 0.18 ms per uncached token + 20.1 ms per output token.

**Implication for the hypotheses (a prediction, not a result).**
- At ≤ 4,096 tokens, a long cached history costs very little per call. A summary costs decode time: 128 tokens ≈ 2.6 s.
- On latency, compression has almost nothing to recover. Its plausible value is **depth**: completing more rounds than the window allows.
- §5 of the protocol quantifies this before any data.

## Sources

- https://arxiv.org/abs/2310.05736 · https://arxiv.org/abs/2310.06839 · https://arxiv.org/abs/2310.04408 · https://arxiv.org/abs/2304.08467
- https://arxiv.org/abs/2310.08560 · https://arxiv.org/abs/2504.19413 · https://arxiv.org/abs/2502.12110
- https://arxiv.org/abs/2510.00615 · https://arxiv.org/abs/2611.30412 · https://arxiv.org/abs/2610.07863 · https://arxiv.org/search/?query=context+compression+prefix+cache&searchtype=all
- https://arxiv.org/abs/2309.17453 · https://arxiv.org/abs/2306.14048 · https://arxiv.org/abs/2404.14469
