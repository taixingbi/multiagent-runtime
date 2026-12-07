# Cross-Experiment Findings: E1, E1.5, E1.5s, E1.6

Research review, 2026-12-07 (CPU only).
- **Tags:** **complementary** = findings that fit together; **conditional** = holds only for a workload or regime; **tension** = findings that seem to conflict until a condition is named.
- **Cross-experiment comparisons are exploratory.** The experiments used different workloads, seeds and serving modes, so no comparison below is a controlled contrast.

## 1. KV-cache reuse vs computational efficiency

| Evidence | Experiment |
|---|---|
| APC captures all available reuse below capacity; layout decides how much exists | E1 |
| Reuse 0.65 under P3 saves only 13–16% of workflow time; decode is 76–88% of request time | E1 |
| Cached-fraction gains of +0.30 to +0.40 (P3 vs P0) are worth 2–5% of wall time in loops and fan-out | E1.6 H5 / H6 |
| Cost model: 0.18 ms per uncached token vs 20.1 ms per output token, a ratio of about 1 : 110 | E1.6 B00 |
| **Above capacity, reuse loss is a throughput collapse:** −45% (E1), and 447k recomputed tokens per run at c = 24 (E1.5) | E1, E1.5 H1a |

**Synthesis (conditional).** Below the KV cliff, reuse is a **second-order** efficiency lever: it saves prefill, which is cheap relative to decode on this model and GPU. Above the cliff, *losing* reuse is first-order, because the recompute prefill crowds out decode in every batch.

So the value of reuse is asymmetric:
- gaining it is worth a few percent;
- losing it under pressure is worth tens of percent.

This is why layout matters more under load than in isolation. E1.6 cannot show it, because one session never approaches the cliff (KV peak 0.06).

**Tension, partitioned context.** "Give each agent less context" sounds like an efficiency gain. E1.6 shows it is a 5.6% loss under APC, because shared prefixes are cached and slices are not. Under KV pressure the sign could flip: partitioned branches hold less KV per workflow, so more workflows fit before the cliff. **That has not been tested.** It is one of the clearest single-variable questions the existing evidence raises.

## 2. GPU utilization vs useful work

| Evidence | Experiment |
|---|---|
| nvidia-smi utilization reads 91–99% (E1.5 cliff) and 86–95% (E1.6, every topology) whether the GPU does useful decode, recomputes evicted prefixes, or runs one sequence at batch 1 | E1 B07, E1.5, E1.6 |
| Power is flat at about 300–310 W across batch 1–8 | E1.6 |
| Decode step time rises only 5% from batch 1 to 8 for a single decode-only workflow [post hoc] | E1.6 |
| Under multi-workflow load (WL-A, 2,400-word documents), mean ITL is 20.3 ms at about 1 running request, 33.9 ms at about 7, 50.6 ms at about 14, 63 ms at about 17, then 115–250 ms past the cliff [post hoc, `results/review/cross_itl.json`] | E1.5 |

**Synthesis (complementary, and the main cross-experiment insight):**
- **The kernel-busy metric is not a measure of useful work** on this stack. The GPU is "busy" at batch 1. The batch headroom that fan-out exploits (E1.6) is invisible to nvidia-smi, and so is the recompute waste above the cliff (E1, E1.5).
- **Better proxies:**
  - effective decode batch and decode tok/s (E1.6);
  - re-stored tokens from KV events (E1.5);
  - energy per completed workflow.
- **Batch headroom is plentiful in isolation and scarce under load.**
  - In one session, decode-only batches up to 8 cost +5% per step.
  - With other workflows' prefills interleaved, about 7 running requests already raise ITL by 67% (33.9 vs 20.3 ms), and about 14 raise it 2.5×.
  - The cause is not decode batching; it is chunked prefill of long documents sharing the step budget.
  - **Prediction (untested):** fan-out's latency gain shrinks as concurrent load rises, and its energy gain turns into a zero-sum share of an already-busy batch.
- **Untested link to E1.5 H3:** fan-out adds concurrency to the decode batch, which E1.5 showed binds *before* KV. A fan-out-heavy workload would hit the decode-contention limit sooner, and a concurrency limit counted in workflows would under-count its load.

## 3. Topology vs resource consumption

| Evidence | Experiment |
|---|---|
| At matched output, topology changes demand by only 0.5–3%; all latency effects are structural | E1.6 §5a |
| Input tokens rise 1.3–3.3× with fan-out and 1.6–3.5× with loops, but uncached tokens only 1.1–1.6× (P3) | E1.6 |
| KV footprint per workflow is tiny in one session (gauge ≤ 0.06) | E1.6 H4 |
| The KV cliff onset follows pool / per-workflow footprint | E1.5 H1 |
| T4 composes the effects of T2 and T3 multiplicatively | E1.6 X01 |

**Synthesis (conditional).**
- **In isolation** (E1.6), topology is a latency and energy lever, almost free in tokens.
- **Under concurrency** (E1.5), what matters is footprint and step contention.
  - **Footprint:** fan-out with a shared prefix adds little footprint (shared blocks), but each branch's private suffix and output add KV. The ledger's no-sharing bound rises 5× from k = 1 to 8 (0.04 → 0.20).
  - **Step contention:** fan-out multiplies concurrent decodes.
- E1.5's footprint model (c* = pool / F) and E1.6's Amdahl model (σ + (1 − σ) s(k) / k) are each validated in their own regime. **No experiment has measured the regime where both apply.** That is the gap §1 and §2 point at.

## 4. Token budget vs actual serving pressure

| Evidence | Experiment |
|---|---|
| A token budget holds KV pressure constant across WL-A and WL-M but admits about 2× as many concurrent workflows on WL-M, and loses to a fixed limit there | E1.5 (evidence review) |
| Under a latency SLO, decode contention binds before KV | E1.5 H3, E1.5s B01 (KV peak ≤ 0.63 everywhere) |
| A W0-calibrated budget mis-fits in both directions: prefill-heavy wants 0.5×, decode-heavy 1.5× | E1.5s H1 |
| Token-volume matching did not equalize load | E1.5s P1 |
| Matched output tokens do not equal matched computation: input and uncached tokens and call counts differ; a cost model is needed | E1.6 T16-D09 |

**Synthesis (complementary).** Three experiments agree from different directions: **raw token counts are a poor proxy for serving pressure on this stack.** What predicts time is a weighted sum, about 1 output token ≈ 110 uncached prompt tokens (E1.6 cost model), plus a contention term that depends on what else is in the batch (E1.5, E1.5s).

- A KV-token budget weights prompt tokens heavily, which is roughly the inverse of their time cost. That explains why it over-admits decode-heavy work and under-admits prefill-heavy work, the direction of E1.5s's regret.
- **Testable implication (CPU-checkable first):** a budget in *cost-model seconds* rather than KV tokens should reduce E1.5s regret on EQ-P and the OUT-* shapes. It can be screened offline against existing E1.5s traces, as a simulation and not a claim, before any GPU work. This would be a new controller and is not approved.

## 5. Single-session efficiency vs multi-session contention

| | Single session (E1.6) | Multi-session (E1, E1.5, E1.5s) |
|---|---|---|
| Binding resource | Serial share of the pipeline (Amdahl) | Decode contention, then KV capacity (cliff) |
| KV | ≤ 0.06 of pool | Up to the cliff; collapse past it |
| Value of reuse | 2–5% | Tens of percent when lost |
| Best structural lever | Fan-out (0.29–0.59×) | Admission control (+0.18 wf/s vs native), simple limits |
| nvidia-smi utilization | 86–95% | 91–99% |

**Tension.** E1.6 says "fan out"; E1.5 says "admit fewer". Both are right in their regimes. The open question is where the crossover lies, and whether a controller should trade fan-out width against admitted sessions (width × sessions ≈ constant decode batch). No experiment measures this.

## 6. Server telemetry vs application-level observability

| Evidence | Experiment |
|---|---|
| vLLM counters showed no eviction loss (no block histograms; recompute counter 0) | E1 |
| KV events, once enabled, give exact per-block evidence; observability overhead ≤ 1.4% | E1.5 G-T |
| Black-box (response-only) token budget keeps 98% of the gain; telemetry added nothing | E1.5 H4 |
| Prefix-cache counters failed validation; the KV gauge lags ≤ 0.85 s | E1.5s G-T2 |
| Client-side ledger (`cached_tokens`, timings, dependency graph) supported every E1.6 metric, including critical path and prefix reuse | E1.6 |

**Synthesis (complementary).** On this stack, **application-level observation is sufficient and often more trustworthy than server telemetry.**
- The client ledger reproduced what the engine counters missed or mis-reported.
- Telemetry earned its keep only as *research instrumentation* (KV events proving the eviction mechanism), not as a *control signal*.

**Conditional:** this was shown only where KV does not bind under the controllers tested. E1.5s P2 (deferred) was designed to test the case where it does (halved pool, B05). That question remains open.

## 7. Map: what depends on what

| Finding | Holds when | Breaks (or is untested) when |
|---|---|---|
| Fan-out ≈ σ + (1 − σ) s(k) / k | One session; s(k) flat (decode-only batch ≤ 8) | Multi-session load (s rises; untested); compute-saturated GPUs; larger models |
| Loops cost their tokens only | APC + append-only layout | P0 layout (+2–3%); context limit (P3 fills about 2.4× faster) |
| Reuse is second-order | Below the KV cliff | Above it, where loss is first-order |
| Decode binds before KV | Latency SLOs, 64-token outputs, the workloads tested | KV-bound shapes (halved pool; E1.5s B05 untested) |
| Telemetry adds nothing as a control signal | Decode-bound regimes | KV-bound regimes (untested) |
| Partitioned context is slower | One session, APC | Under KV pressure (sign may flip; untested) |
| No quality effect of topology or layout | n = 120, one seed | Effects < 10 points are undetectable |
