# E1.7-Prefix Recommendation (Pilot Gate)

2026-12-07. Evidence: `e1_7_prefix_pilot_report.md`. Rule: `e1_7_prefix_protocol.md` §7, frozen before data.

## Decision: NO-GO. Close this direction as a negative result.

| Gate question | Answer |
|---|---|
| Do simultaneous Executors redundantly prefill a cold shared prefix? | **No.** 0 redundant tokens under vLLM's default, in all 90 cells (measured; server and client counters agree exactly) |
| Does explicit precomputation (C) reduce computation? | **No.** Total prompt tokens computed are identical to the default. C only moves the prefix prefill into a separate warm-up request, so the hit rate rises without any saved work |
| Does it outweigh its overhead? | **No.** B is +1.0% to +2.5% slower than A (Holm-significant in 8 of 9 cells); C is +0.3% to +2.2% slower (slower in 77 of 90 paired reps). Energy is never lower |
| When would proactive scheduling win? | Only in diagnostic D, which takes the prefix prefill off the measured path: −1.5% to −13.8%, growing with L. That gain is the prefill time of the prefix, which cannot be removed by scheduling the Executors differently, because the prefix contains the Planner's output |

**Reason (inferred from source and docs, consistent with all measurements).** vLLM 0.17.1 registers full prefix blocks in the prefix cache when a request is scheduled, so later requests in the same step reuse them ("so that the block can be reused by other requests in the same batch", vLLM design doc). The parallel Executors therefore already share the prefix computation. The cache-salted diagnostic X shows the cost if they did not: up to +103% latency and 14,280 extra prompt tokens at k = 8, L = 2,048.

## Not proposed

No adaptive shared-prefix scheduler (the protocol's GO branch) is proposed:
- there is no redundancy to remove in the default engine;
- both proactive strategies cost latency in every cell.

## What the pilot does point to (hypotheses only; none is approved or started)

1. **Moving prefix prefill off the critical path is the only remaining gain**: D's −1.5% to −13.8%.
   - The static part of the Executor prefix (system line + documents) is known before the Planner finishes. It could be prefilled *while the Planner decodes*; only the Planner's output would then be on the critical path.
   - **But this is already achievable without a scheduler**: put the shared documents first in both Planner and Executor prompts (E1's shared-first or append-only layouts, P1/P3). The Planner's own prefill then caches them.
   - E1.6's P3 runs show exactly this: Executor branch 0 already reports 1,520–1,728 of about 1,750 prompt tokens cached (B02 T2k8 P3).
   - Here the protocol deliberately used role-first prompts so the prefix would be cold. A layout change, not a scheduling mechanism, is the practical recommendation, and it is already documented (E1 finding 2; E1.6 H5/H6).
2. **Engines or frontends without same-batch reuse.** The gain of explicit prefix-first submission (SGLang fork's "sends the prefix first as a hint") depends on the engine. On vLLM 0.17.1 it is unnecessary. Any claim for other engines needs its own measurement; nothing here supports it.
3. **Multi-session load** (excluded here). Whether prefix timing matters when other workflows compete for the step budget belongs to the multi-session candidate E1.7 in `next_stage_recommendation.md`, which remains unauthorized.

## Status

- **Completed within authorization:**
  - CPU preparation, literature and implementation review;
  - V01 validation and P01 pilot: 460 executions, 0 failures, about 0.47 GPU-h of 2.
- **Serving:** S-orig unchanged throughout.
- **Not done, by instruction:**
  - no multi-session E1.7, no E2, no E1.5s P2;
  - no AWS or Bedrock;
  - no push;
  - no change to E1–E1.6 data or protocols;
  - the user's uncommitted `.gitignore` edit and raw traces are untouched.
