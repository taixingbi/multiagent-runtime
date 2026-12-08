# E1.8-Context Protocol: Cache-Aware Context Management for Loop and Hybrid Workflows (P0)

Platform 3, `multiagent-runtime`. Written 2026-12-07 (CPU only).

**Status: proposed, awaiting approval at G-E1.8-P0.** On approval, this protocol is frozen in a commit before any GPU data. Its decision rules may not change after data. Literature: `e1_8_context_literature_review.md`.

## 1. Questions and hypotheses (all unverified)

- **RQ1.** How does accumulated history change computation, KV use and latency per round?
- **RQ2.** When does keeping the full history become inefficient?
- **RQ3.** Does compression invalidate cached prefixes, and what does reconstruction cost?
- **RQ4.** Can reduced future computation pay for compression and reconstruction?
- **RQ5.** Can a simple threshold rule decide when to compress without hurting answers?

| H | Statement (owner's brief) | Operational test |
|---|---|---|
| H1 | Append-only context maximizes prefix reuse but increases context length and later decode cost | (a) A has the highest cached fraction of all strategies; (b) A's decode step time grows with context, and the growth is ≥ 5% between the first and last executor call of a workflow |
| H2 | Compression reduces later context-processing cost but may invalidate cached prefixes | (a) The post-compression call's uncached tokens exceed A's at the same round; (b) the input tokens of later calls fall below A's |
| H3 | A workload-dependent break-even exists where compression beats full history | Some (growth, n) cell where C or D has a lower e2e than A, under the GO rule (§7) |
| H4 | Adaptive (threshold) compression beats fixed compression on the latency–quality–computation trade-off | D vs C, paired: lower e2e at equal or better retention and accuracy |

## 2. Pre-registered prediction from existing measurements (written before any E1.8 data)

**Cost model** (E1.6 B00; R² = 0.99996), plus the measured decode-context slope (0.127 ms per 1k context tokens per output token, E1.6 post hoc):

| Quantity | Value |
|---|---|
| Cost of one summary of S = 128 tokens: a + b · uncached + c · S, with its prompt mostly cached (append-only) | ≈ 0.035 + 0.05 + 2.57 ≈ **2.7 s** |
| Saving per later round from removing H = 2,000 history tokens: decode (E + V = 320 output tokens × 0.254 ms) + prefill (≈ 0, because history is cached under A) | ≈ **0.08 s per round** |
| Break-even for C on latency | ≈ 33 later rounds per compression: **impossible inside 4,096 tokens** |
| Sliding window B1: the retained round is re-prefilled every call (≈ 760 tokens × 0.18 ms × 2 calls) | **+0.27 s per round**, against ≈ 0.08 s saved: net slower |

**Prediction:**
- **Latency:** NO-GO. Every strategy is ≥ A wherever A completes.
- **H1(a) holds; H1(b) fails** (decode growth ≈ 1.5%, not ≥ 5%).
- **H2(a) holds** (reconstruction is visible but small); H2(b) holds.
- **H3 latency fails.** The only systems value of B, C and D is **depth**: completing rounds A cannot fit.
- **Retention:** B loses a round-1 fact once the window passes it; C and D keep it only if the summary does.

The pilot tests this prediction. It does not assume it.

## 3. Strategies

All strategies use P3 (append-only) within whatever context they keep. The system prompt, the shared context (task + documents), the planner template and the planner output are **never** compressed. That prefix stays cached across compressions.

| Code | Strategy | Context for each call |
|---|---|---|
| **A** | Full history (baseline) | Full P3 transcript |
| **B1** | Sliding window | Prefix + the most recent **1** completed round (executor + verifier) + the current turn. Older rounds are dropped. The retained round sits after the prefix at a new position, so it is re-prefilled (reconstruction cost) |
| **C2** | Periodic compression | After rounds 2, 4, 6 (only if a later round exists): a **Summarizer** call (same model). Its prompt is the current transcript plus a fixed instruction (append-only, so mostly cached). Context becomes: prefix + `SUMMARY OF EARLIER ROUNDS` + the rounds since the summary. Summary: 128 tokens fixed (controlled) or ≤ 256 natural |
| **D80 / D60** | Threshold compression (deterministic) | Before each executor call from round 2 on, the orchestrator `/tokenize`s the next executor prompt and projects the round's peak prompt (+ E + verifier template + V, using the configured budgets). If it exceeds τ × 4,096 (τ = 0.8 or 0.6), it compresses first, as in C. Tokenize time counts |

- **Summarizer instruction** (fixed text, frozen with the protocol): "Summarize the workflow history above for the next round. Preserve all key facts, evidence, constraints, unresolved issues, the latest verifier feedback, and any codes or identifiers exactly."
- **Every compression call, tokenize call and reconstruction prefill is inside the workflow's end-to-end time and energy.**

## 4. Matrix

| Regime | Topology | Growth | Rounds n | Strategies | Reps | Workflows |
|---|---|---|---|---|---|---|
| **Controlled** (synthetic, 300-word document, fixed-length outputs) | T3 loop | low: E 64, V 32 per round (≈ 536 tokens per round); high: E 256, V 64 (≈ 760) | 2, 4, 8 | A, B1, C2, D80, D60 | 3 paired seeds | 2 × 3 × 5 × 3 = 90 |
| Controlled | T4 hybrid, k = 2 (E split over branches) | high | 2, 4 | A, B1, C2, D80 | 3 | 2 × 4 × 3 = 24 |
| **Natural** (real tasks: 15 GSM8K + 15 HotpotQA from `data/e1/tasks.jsonl`; natural outputs capped at 768; JSON schemas as E1.6) | T3 loop | natural | 4 | A, B1, C2, D80 | 1 (T = 0) | 30 × 4 = 120 |

- **Planner output:** 128 tokens (controlled).
- **Projected A depth (controlled, before data):** about 4 rounds at high growth and about 7 at low growth before the 4,096 limit. So A completes n = 2 and 4, and **overflows at n = 8**. A context overflow is a measured outcome: the workflow stops, `rounds_completed` is recorded, and there is no retry. The exact boundary is measured in V01.
- **Cache state:** `reset_prefix_cache` before every workflow. Strategy order is shuffled within each (seed, cell); cells are shuffled.
- **Identical inputs:** within a (seed, cell) every strategy uses the same document, planner prompt and budgets.
- **Retention probe (controlled only, untimed, after the workflow):**
  - Round 1's executor note carries a seeded code ("Reference code: KX-####").
  - After the final round, one extra request asks for the code (natural output, ≤ 16 tokens, T = 0), using the context the strategy would give a next round.
  - The probe is excluded from e2e and energy.
- **Natural regime:**
  - Final answer by the E1.6 rule (`src/e16/answers.py`); E1 evaluator, run locally only (gold answers never leave this machine).
  - An overflowed workflow scores as incorrect and incomplete.

## 5. Measurements

Per request: context length (prompt tokens), cached and uncached tokens, TTFT, decode step time, output tokens.

Per workflow:

| Measure | Notes |
|---|---|
| e2e (**primary**) | Includes all summarizer, tokenize and reconstruction work |
| Prefill phase per call | — |
| Rounds completed and completion | Completion = no overflow |
| Compression calls | Count, latency, input/output tokens |
| Reconstruction tokens | Uncached tokens on the first call after a compression or window shift |
| Prefix hit rate | Σ cached / Σ input |
| Total computed prompt tokens | Server `prompt_tokens_by_source[local_compute]` delta per workflow; cross-checked against client `cached_tokens` |
| KV peak | `/metrics` gauge at 0.25 s |
| Energy | nvidia-smi 100 ms; coarse, see §8 |
| Max sustainable depth | Rounds completed at n = 8 |
| Retention | Probe exact match |
| Accuracy (natural) | — |

**Figures** (after data):
1. Context length vs round, per strategy and growth.
2. Cached fraction vs compression frequency.
3. e2e vs context length.
4. Compression overhead vs computation saved.
5. Accuracy and retention vs compression ratio.
6. Observed break-even, if any.

A higher hit rate is never read as lower computation; computed tokens and e2e decide.

## 6. Validation gate V01 (first GPU step after approval; about 6 min)

V01: one seed, high growth, n = 4, all five loop strategies, plus one natural task per domain.

| Check | Criterion |
|---|---|
| V-err | 0 failed requests other than a designed overflow |
| V-ident | Identical planner prompt and output across strategies in a cell |
| V-cache | Under A, every call after the first reuses ≥ 90% of the previous prompt. After a compression, the next call reuses at least the never-compressed prefix (system + shared context + planner turn) |
| V-recon | Server `local_cache_hit` = client Σ cached tokens (incl. summarizer and probe) within 2% |
| V-len | A at n = 4 high growth completes; the projected overflow round at n = 8 is recorded |
| S-orig | Server args equal S-orig; one GPU process; idle |

If V-cache or V-recon fails, cache effects cannot be measured reliably. **Stop and report.**

## 7. Frozen decision criteria (G-E1.8-pilot)

- **Unit:** the paired seed (controlled), the task (natural).
- **Contrast:** strategy vs A, Δ = (S − A) / A in e2e, in cells where A completes.
- **Statistics:** with 3 seeds, a sign test cannot reach p < 0.05, so the controlled criteria are **magnitude plus consistency**, reported descriptively. Natural accuracy uses McNemar, descriptive.

| Outcome | Rule |
|---|---|
| **GO (efficiency)** | Some B1/C2/D in some controlled cell where A completes has median Δe2e ≤ −5% with all 3 seeds < 0, **and** retention ≥ A's − 10 points in that cell, **and** natural accuracy ≥ A's − 5 points on the tasks A completes |
| **Capacity finding** (reported; not GO on its own) | At n = 8, which strategies complete, at what e2e, and with what retention |
| **GO (capacity)**: a separate, stricter rule | In the natural regime, A completes < 90% of tasks while some strategy completes ≥ 98% **and** its accuracy over all 30 tasks (overflow = wrong) exceeds A's by ≥ 5 points. Only then is a cache-aware depth policy worth proposing |
| **H4** | D beats C if, in ≥ 2 of 3 comparable cells, D's median e2e is lower by ≥ 2% with retention not lower |
| **NO-GO** | Neither GO rule is met. Record the negative result and close the direction |

**If either GO:** propose (not build) a cache-aware policy (when to compress, where to cut the history so the cached prefix survives, summary length) with its decision inputs (context length, remaining budget, projected rounds, prefill and decode cost, compression cost).

## 8. Measurement limitations

- One GPU, one 7B model, vLLM 0.17.1 S-orig, one session; max-model-len 4,096. Engine-level KV compression is not available or in scope.
- In a single session the KV cache never binds (E1.6 peak ≤ 0.06), so KV-memory benefits of compression cannot appear here.
- Controlled outputs are fixed-length synthetic text, so summaries there are content-poor. Retention is measured only by the planted-code probe.
- Natural regime: 30 tasks, one seed, so accuracy differences under about 15–20 points are not detectable. It is descriptive only.
- Energy from nvidia-smi `power.draw` (about 1 s averaging, about 0.5 s updates) is coarse for workflows under 10 s. Latency and computed tokens are primary.
- The summarizer is the same 7B model. Better summarizers, or learned compressors (gist tokens, LLMLingua), are not tested.
- MAFB role templates make up about 440 tokens of each round's growth in P3. A layout that re-sent shorter instructions would change the growth rate. That is not varied here, and is noted as a confound for generalization.

## 9. GPU estimate and stopping

| Run | Workflows | Estimate |
|---|---|---|
| V01 | about 7 | 6 min |
| Controlled loop | 90 | ≈ 38 min (high growth about 16 / 29 / 56–64 s for n = 2 / 4 / 8; low growth about 7 / 11 / 20–28 s) |
| Controlled hybrid | 24 | ≈ 10 min |
| Natural | 120 | ≈ 40 min (about 20 s per workflow) |
| **Total** | **about 240** | **≈ 1.6 GPU-h** (cap 2.0) |

- **Stop rule:** if cumulative runner wall time reaches 1.9 h, the current run finishes its current cell and stops. Remaining natural tasks are dropped and reported.
- **Infrastructure:** S-orig unchanged (no restart). Node runner `~/e18c_runner/`; results in `results/e1_8c/`.
- **Code to write on approval** (CPU, about 1.5 h): an E1.8 context module (window, summarizer, threshold) over `src/e16/prompts.py`, without changing E1.6 code; a runner; analysis; mock tests.

## 10. Integrity

- Pilot data are never pooled with E1–E1.7 data.
- Every workflow is kept, including overflows.
- Negative results are reported.
- Measured quantities are kept separate from inferences about the engine.
- E1–E1.7 data and protocols are not modified.
- The user's uncommitted `.gitignore` and raw traces are untouched; only this phase's files are committed.
- No E1.5s P2, multi-session E1.7, E2, AWS or Bedrock.
