# E1 B05 — Native Prefix Caching (original prompt layout P0)

Status: **synthetic performance arms done (2026-12-04 13:32–13:52 ET, measured on gpu-node-1 against localhost).** The real-task correctness arm is being repeated after the schema-order fix (E-D12) and is appended below. Token-level LCP analysis (`analyze_prefix.py`) runs between GPU blocks so that its `/tokenize` calls cannot disturb timing.

Setup: APC on (original server); `/reset_prefix_cache` before every run; 12 synthetic workflows per run, run one at a time; 64 fixed output tokens per request; P0 layout (MAFB-native: role template in the system message, then task and documents). Three independent repetitions per condition, each with distinct documents. Values below are the mean over the 3 runs with the min–max across runs in brackets. The run is the unit of replication.

## Results

| Condition | Input tok/request | Cached-token fraction | TTFT p50 (ms) | Workflow latency p50 (ms) | Server prefill (ms) | Server decode (ms) |
|---|---|---|---|---|---|---|
| W1 single agent, cold | 1,739 | 0.101 [0.101–0.101] | 346 [345–347] | 1,609 [1,608–1,612] | 337 | 1,264 |
| W2 P→E→V, cold | 1,844 | 0.111 [0.111–0.111] | 350 [349–350] | 4,863 [4,852–4,871] | 350 | 1,266 |
| W2 P→E→V, **warm** (identical workflow already cached) | 1,844 | 0.995 [0.995–0.996] | 32 [32–32] | 3,887 [3,887–3,888] | 23 | 1,264 |
| W3 fan-out, 3 agents at once on one context, cold | 1,773 | 0.116 [0.116–0.116] | 821 [776–844] | 2,277 [2,274–2,281] | 721 | 1,530 |
| W2 cold, documents 300 words | 703 | 0.292 | 139 | 4,203 | 137 | 1,260 |
| W2 cold, documents 600 words | 1,084 | 0.189 | 197 | 4,366 | 191 | 1,261 |
| W2 cold, documents 1,200 words | 1,844 | 0.111 | 350 | 4,863 | 350 | 1,266 |
| W2 cold, documents 2,400 words | 3,367 | 0.061 | 676 | 5,887 | 673 | 1,281 |

All 726 synthetic requests succeeded, with 0 preemptions. Run-to-run variation is below 1% for every metric except W3 TTFT, where concurrent prefills interleave.

## Answers to the B05 questions

1. **Do Planner, Executor and Verifier share a token-identical prefix?** Under P0, essentially no. The absolute number of cached tokens is a constant **≈205 per request** at every context length (703 × 0.292 ≈ 1,084 × 0.189 ≈ 1,844 × 0.111 ≈ 3,367 × 0.061 ≈ 205). That is the role template in the system message. It is reused **across workflows by the same role**, not across roles within a workflow. The documents, which all three agents receive, are never reused, because each role's different template comes first.
2. **How much input is reused?** 6–29% at these lengths, and the fraction *falls* as shared context grows. Under P0 reuse does not increase with shared-context length; it only becomes a smaller share of a larger prompt. Token-level LCP analysis will confirm the ≈205-token boundary.
3. **Does placing role instructions first prevent reuse of later common content?** Yes. This is the mechanism behind (1). B06 tests whether P1–P3 recover the shared documents.
4. **Chat-template effects.** B02 showed that unrelated prompts share exactly one 16-token block (system-role opener). Here the reusable prefix extends through the role template and stops at the first task-specific token.
5. **Does caching improve TTFT but not total workflow latency?** Yes, measured directly. A fully warm workflow cuts TTFT **11×** (350 → 32 ms), but W2 workflow latency only falls by **20%** (4,863 → 3,887 ms). Decode, at 3 × 64 tokens and 50 tokens/s (≈1,265 ms per request), takes 78% of cold and 98% of warm workflow time. With 64-token outputs, decode is the dominant cost and prefix caching cannot address it.
6. **Concurrency within a workflow (W3).** Three agents on the same context at the same moment get no extra reuse (0.116), because their prompts diverge at the role template and they are prefilled together. TTFT rises 2.3× (350 → 821 ms) from batched prefill, and decode slows 21% (1,266 → 1,530 ms) from batching.

## Notes

- "Warm" re-runs exactly the same request sequence after a warm-up pass. It is an upper bound (everything cached), not a realistic workflow.
- Prefill time scales at about 0.2 ms per uncached token, consistent with B02.
- The first B05 attempt (13:19–13:25 ET) was measured over Wi-Fi and is excluded (E-D11).
