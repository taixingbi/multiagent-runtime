# E1.8-Context Recommendation (Pilot Evaluation Gate)

2026-12-07. Evidence: `e1_8_context_pilot_report.md`. Rules: `e1_8_context_protocol.md` §11.4, frozen before data.

## Decision: NO-GO for context compression. Close the direction as a negative result.

| Question (owner's brief) | Answer from the pilot |
|---|---|
| How does accumulated history affect computation, KV and latency? | Under APC with an append-only layout, the history is cached. Per-call uncached tokens stay about 50 (A2) whatever the context length. Decode slows only +1.4% from about 1k to about 3.3k tokens. KV never exceeds a few percent of the pool. **Latency is set by output tokens, not by history length** |
| When does the full history become inefficient? | Not on latency within 4,096 tokens. It becomes **infeasible** (overflow) when the role instructions are re-sent every round: A fails all 24 natural 8-round tasks |
| Does compression invalidate cached prefixes? | **Yes, measurably.** The first call after a summary or window shift computes 324–555 uncached tokens, against 48–49 for A2. The never-compressed prefix (system, task, planner turn) does survive |
| Can reduced future computation pay for compression and reconstruction? | **No.** Every compressing workflow computed *more* prompt tokens than A2, and took 9.5% to 82% longer when compressing on a schedule. A summary costs 2.6 s (128 tokens) to 5.1 s (natural, 256 tokens); the context it removes was almost free |
| Can a simple threshold decide when to compress without hurting answers? | D80 is the least harmful compression rule, because it rarely fires (≈ +0.3%, accuracy −1 task, retention 96%). But it is never better than not compressing (A2) |

## The positive finding is not compression

**Removing repeated role instructions while keeping the full, append-only history (A2):**
- cuts context growth per round by 49–69%;
- turns 0 of 24 completed natural 8-round workflows into 24 of 24 (accuracy 70.8%, planted code retained 100%);
- is 0.3–2% faster than A at equal rounds, and computes about 40% fewer prompt tokens at 4 rounds.

**What this is.** It is a prompt-layout result, in the same family as E1's shared-first layout finding and E1.6's P3 results. It is **not** context compression, and it is not novel as a technique.

**Practical recommendation (no experiment needed).** Workflows on this stack should send a role's full instructions once per context and keep the history append-only. Compression should be considered only once even that layout no longer fits.

## Not proposed

No cache-aware compression policy is proposed:
- the frozen efficiency and capacity rules both fail against A2;
- no break-even region exists inside the 4,096-token window on this stack.

## Where compression could still matter (hypotheses only; none approved or started)

1. **Beyond the window with A2.** At high growth, A2 still overflows after round 7. A2 plus a threshold summary that fires only near the limit (D80) completed 8 rounds there, at the cost of +19% e2e over A2's 7 rounds (57.6 s vs 48.4 s) and lower retention.
   - Whether that trade is worth having depends on whether more loop rounds improve answers.
   - E1.6 B05 and this pilot give no evidence that they do: revision rounds did not raise accuracy.
2. **Longer contexts or KV-bound multi-session serving.** Compression's KV-memory benefit cannot appear in one session at ≤ 4k tokens. That regime belongs to the unauthorized multi-session E1.7 candidate or to E2.
3. **Cheaper compressors** (extractive selection, learned compressors such as LLMLingua or gist tokens, or summaries off the critical path). The 2.6–5.1 s generative summary dominated every compression cost here.
   - DMC-5 (arXiv 2611.30412) already targets cache-preserving compression.
   - Any follow-up would start from its full text.

## Status

- **Completed within the authorization:** P0, Amendment 1, V01 and the P01 controlled and natural pilots. 203 workflows, 0 errors, **1.47 GPU-h** of 2.
- **Serving:** S-orig unchanged.
- **Not done, by instruction:** no multi-session, multi-GPU, AWS or Bedrock work; no training; no E2; no E1.5s P2; no multi-session E1.7; no push.
- **Preserved:** earlier results and protocols. The user's uncommitted `.gitignore` edit and raw traces are untouched.
