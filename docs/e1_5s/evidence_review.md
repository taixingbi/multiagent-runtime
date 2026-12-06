# E1.5s Evidence Review: What E1 and E1.5 Already Show About Token-Budget Generalization

Written 2026-12-05 (P0, CPU only). Sources: `src/e15/policies.py`, `src/e15/driver.py`, `scripts/e15_make_manifests.py`, `configs/e1_5/profile_hist.json`, `docs/e1_5/{decisions,gate_e15a,final_report}.md`, `docs/e1_*.md`, and the raw B05_confirm/B06 run directories (`sched_trace.jsonl`, `metrics_ts.jsonl`, `request_ledger.jsonl`). Numbers marked *recomputed* were derived here from E1.5 raw data; nothing in E1 or E1.5 was modified.

## 1. The exact token-budget accounting

`TokenBudget.decide` (`src/e15/policies.py`) admits whole workflows in FIFO order while

    Σ_{w in flight} f̂(w)  +  Σ_{w admitted this decision} f̂(w)  +  f̂(head)  ≤  B

and always admits one workflow if nothing is in flight. It runs on every state change and every 50 ms. It never rejects.

The footprint estimate `f̂(w)` (`est_tokens`) depends on the information mode:

| Mode | f̂(w) | Source |
|---|---|---|
| white, app | max over stages of the profile prompt estimate + `out_tokens` | `configs/e1_5/profile_hist.json`: static per class. Long = [3386, 3434, 3579] from 15 B01_confirm WL-A runs (990 requests per stage); short = [704, 752, 896] from **one** isolated pilot run (8 requests per stage) |
| black | max of (prompt + output tokens) over the last 32 completed requests of the same class; prior 4,000 until the first response | `ClientStats.learned` |

Consequences of this definition:

- **It counts KV footprint only.** One workflow counts as its largest request: the verifier prompt plus output, because each stage's prompt extends its parent's cached prefix (E1.5 H1). Nothing bounds the number of concurrent sequences, decode tokens per step, or prefill work. These are the quantities behind decode contention.
- **It is not cache-aware across workflows.** Shared documents (WL-B) are counted once per workflow. Lost reuse (WL-I, or evicted prefixes) is not counted at all.
- **The app/white estimate is static.** If document length or output length changes, the profile is stale until someone rebuilds it. The black estimate adapts, but with a lag of up to 32 requests, and it is a running **max**, so it rises fast and falls slowly.
- **Output length is assumed known exactly.** All E1/E1.5 requests use `ignore_eos` with `min_tokens = max_tokens` (fixed-output mode), so `out_tokens` is never wrong. Output-length uncertainty was never tested.

## 2. How the budget was calibrated

- **Grid (frozen at G-E1.5A, before tuning data):** B ∈ {0.85, 1.0} × pool = {63,403, 74,592} tokens. The grid is anchored to **KV capacity**, from first principles (H1). No value below 0.85 × pool was ever tested.
- **Selection (E15-D24):** best goodput on **one pilot seed per workload** (711 for WL-A, 712 for WL-M), on the **same workload shape and rate** as the confirmatory runs. Seeds differ; the shape does not.
- **Result:** 0.85 × pool on both workloads (pilot goodput 0.338 on WL-A, 0.029 on WL-M).
- **E1** had no admission controller; its "budget" mentions refer to vLLM's chunked-prefill token budget (2,048) and the memory budget (`gpu-memory-utilization 0.80`), not to admission.

## 3. Were WL-A and WL-M calibrated independently?

**In procedure yes; in value no.** Each workload chose from the grid on its own pilot seed, and both chose the same value, 63,403 tokens. Because the grid had only two KV-anchored points, neither calibration could have found a budget suited to decode contention. So E1.5 did *not* test whether a budget calibrated on one shape transfers to another. It tested whether a KV-anchored budget works on two shapes, each tuned on its own shape.

## 4. Did any earlier experiment test cross-workload generalization?

**No experiment froze a budget on one workload and evaluated it on another.** What exists:

| Experiment | What varied | Controller | Relevance |
|---|---|---|---|
| E1.5 B02 | KV pool (4 sizes), document length, output length | none (closed loop) | Shows that the **KV cliff** moves exactly with pool / footprint. A footprint budget therefore tracks *KV* pressure across shapes |
| E1.5 B04 | short/long mix | none (closed loop) | Short class inherits long-class decode latency; no KV involvement |
| E1.5 B05/B06 | WL-A vs WL-M, each with its own (identical) budget | fixed, token budget, AIMD, workflow_aware, KV threshold | Incidental cross-shape evidence (§5) |
| E1.5 B06 | information mode | token budget black, workflow_aware app | Black learned estimates ≈ app estimates on **stationary** shapes; no shift tested |
| All open-loop runs | — | — | Stationary Poisson arrivals at one rate per workload; no within-run shift, no burstiness |

## 5. Incidental evidence: equal budgets ≠ equal serving pressure (recomputed)

From `sched_trace.jsonl` of B05_confirm/B06 (3 seeds each; in-flight workflows sampled at each decision, mean over 60–240 s; peak KV from the white-mode server view):

| Workload | Controller | Budget / limit | Mean in flight | Peak in flight | Peak KV usage | Goodput (wf/s) |
|---|---|---|---|---|---|---|
| WL-A | token budget | 63,403 tokens | 11.7–15.0 | 16 | 0.79–0.80 | 0.365 |
| WL-A | fixed | L = 16 | 11.5–14.1 | 15 | 0.74–0.75 | 0.415 |
| WL-M | token budget | 63,403 tokens | 25.2–25.9 | 31–34 | 0.78–0.80 | 0.046 |
| WL-M | fixed | L = 16 | 15.0 | 15 | 0.55–0.61 | 0.136 |
| WL-M | token budget, black | 63,403 tokens | 25.1–25.9 | 31–34 | — | 0.044 |

- **The budget holds KV pressure constant across shapes** (peak ≈ 0.80 on both).
- **It does not hold serving pressure constant.** On WL-M it admits about twice as many concurrent workflows, and each adds a decode sequence. Under a latency SLO the binding resource is decode contention (E1.5 B04, §5), so the same budget gives one third of the fixed limit's goodput.
- **Confound.** WL-M ran at λ = 1.4 wf/s, a rate at which **every** controller missed the SLO for most workflows (best p95 ≈ 46–70 s against SLOs of 16.5–19.0 s). All controlled policies completed the full offered load (throughput 0.807 and 1.465 wf/s); they differ only in latency. The comparison is valid for "which controller is less bad under overload", not for "which generalizes under feasible load". E1.5s must choose rates at which a good controller can meet the SLO.
- **KV telemetry was redundant in E1.5 because KV never bound.** Under every SLO-respecting controller, KV peaked at ≤ 0.80. The white-only KV valve (kv_hi = 0.95) never fired. This is a property of the operating regime, not a general result. Telemetry could matter where KV binds before decode (smaller pool, longer contexts, lower reuse) or where token estimates diverge from real cache pressure (cross-workflow sharing, lost reuse, unknown output lengths).

## 6. Existing adaptive mechanisms

| Mechanism | Adapts | Signal | Mode |
|---|---|---|---|
| `aimd` | workflow concurrency limit | TTFT of each completed request vs target; cut ×0.7 at most every 2 s, +1/limit otherwise | black |
| black estimator | footprint estimate (not the budget) | max of the last 32 observed request sizes per class | black |
| `kv_threshold` | admits one workflow per decision while KV < θ | KV usage gauge | white |
| `workflow_aware` | nothing adaptive except aging and the KV valve | — | app / white |

**No adaptive token budget exists.** AIMD uses only TTFT. It ignores inter-token latency, even though the client already records it from streaming (`itl_p50/p99_ms` in every ledger row), and decode contention shows up there first.

## 7. Telemetry available and its known limits

| Signal | Where | Status |
|---|---|---|
| `vllm:kv_cache_usage_perc` | /metrics gauge, sampled ≤ 4 Hz by `ServerView` | validated against KV events in E1.5 G-T |
| `vllm:prefix_cache_queries_total` / `hits_total` | /metrics counters (already logged in `metrics_ts.jsonl`) | **not yet validated** against ledger `cached_tokens` |
| `vllm:num_preemptions_total` | counter | logged; preemptions were rare (≤ 32 per run) |
| `vllm:prompt_tokens_recomputed_total` | counter | **unusable**: reads 0 throughout although 45–60% of prompt tokens were recomputed (E1 B08) |
| KV events (BlockStored/Removed via ZMQ) | S-obs only | validated (0 sequence gaps); richest direct eviction signal, but not a standard client-facing metric |
| client TTFT, ITL, usage token counts | ledger | always available; black-box legal |

## 8. Is the suspected limitation real?

**Yes, with a narrower mechanism than suspected.**

- A KV-footprint budget **does** generalize as a *KV* controller. It tracks KV pressure across shapes (B02, and the 0.80 peaks above).
- It **does not** generalize as a *latency* controller. Admitted concurrency, and therefore decode contention, varies with workload shape at a fixed budget. On WL-M this cost two thirds of goodput against a simple fixed limit, though under an overload confound.
- **Never tested:** a budget frozen on one shape and evaluated on another at feasible load; any within-run shift; output-length uncertainty; arrival burstiness; cross-workflow sharing or lost reuse under admission control; any adaptive token budget; any condition in which KV binds before decode under admission control.

E1.5s therefore does not duplicate E1/E1.5. It must not re-run the stationary WL-A/WL-M comparison; it reuses those results as context.

## 9. Design implications carried into the protocol

1. **Calibrate on W0 with a grid wide enough to reach decode-bound budgets**, not only KV-anchored ones.
2. **Choose each rate so that admission control is both necessary and sufficient.** Native must fail and a good fixed controller must succeed, to avoid WL-M's everything-fails confound.
3. **Separate estimate staleness from budget generalization.** The app estimator should use what a real client knows before submitting (its own prompt length, its declared `max_tokens`, workflow structure), not a stale class profile. Profile staleness becomes an explicit, separate factor.
4. **Add the decode-side client signal (ITL)** to adaptive controllers. An adaptive controller that sees only TTFT and KV would repeat E1.5's blind spot.
5. **Make output length uncertain** in at least one workload: the client knows only the cap, and the realized length is hidden. Otherwise "token estimate error" never occurs.
6. **Include a regime where KV binds first**, or the KV-telemetry question (H3) cannot have a positive answer by construction.
