# E1 — Research Gap Matrix (B01)

Rows are questions E1 can measure. Columns record whether verified prior work (abstract level; see `e1_literature_review.md`) already addresses each one.

Status key:

- **Covered** — prior work addresses it directly.
- **Partial** — related, but on a different setting or baseline.
- **Open-here** — not found addressed for this setting.

These are the findings of a limited abstract-level search, not proof of absence.

| # | Question | Closest prior work | Status | E1 block | What would count as evidence |
|---|---|---|---|---|---|
| Q1 | Does vLLM APC reuse KV across requests with identical prefixes? | PagedAttention, vLLM APC docs, SGLang | Covered (mechanism) | B02 | Verification only: cached_tokens ≈ ⌊prefix/16⌋·16 |
| Q2 | How many token-identical prefix tokens do P/E/V roles share under the stock chat template? | KVCOMM, RelayCaching (motivate the problem, then use non-prefix reuse) | Partial | B05 | Token-level LCP per role pair; cached_tokens per request |
| Q3 | Does reorganizing prompts (shared-first, private-suffix) raise native reuse, and does it change answers? | Parrot (app-level), CacheBlend (non-prefix) | Partial; the semantic side is rarely measured | B06 | 2×2 factorial (layout × cache) on TTFT and accuracy; role-adherence checks |
| Q4 | Does APC improve TTFT but not end-to-end workflow latency (decode-dominated)? | KVFlow, TokenCake report E2E for their systems | Partial (not for stock APC on a 24 GB GPU) | B05/B09 | Prefill vs decode decomposition per role |
| Q5 | At what concurrency and shared-fraction does LRU eviction in a ~74.6k-token pool erase cross-step reuse? | KVFlow, PBKV, CacheScout (vs LRU, larger GPUs) | Partial | B07/B08 | Hit rate vs concurrency × shared fraction × dependency gap; preemptions |
| Q6 | How far is LRU from an offline oracle (Belady-style) on recorded multi-agent traces? | KVFlow/PBKV compare to LRU online | Open-here for this trace type | B08 | Simulator replay of the block-hash stream: LRU vs OPT hit-rate gap |
| Q7 | Does cross-workflow sharing of partially shared documents (W5) survive concurrency? | TokenDance (All-Gather), Preble (distributed) | Partial | B07 | W5 hit-rate decomposition: intra- vs cross-workflow |
| Q8 | Non-prefix or approximate KV reuse | CacheBlend, KVCOMM, RelayCaching, RebaseKV | Covered; **out of E1 scope** (no engine changes) | — | — |
| Q9 | Tiered or offloaded KV and disaggregation | Mooncake, LMCache, CachedAttention | Covered; **out of scope** (single GPU, no CPU offload configured) | — | — |

**Rules for B10.** Q1, Q8 and Q9 are reported as engineering context only. Q2–Q7 may be reported as empirical observations under this hardware and model. Any "research opportunity" must cite the matching row and note the proximity of KVFlow, PBKV and CacheScout.
