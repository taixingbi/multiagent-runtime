# E1.5s Controller Design

Status: **draft for G-E1.5s-P0 approval.** No code is written until approval. Implementation goes in `src/e15s/` and reuses `src/e15/policies.py` (the `Observation`/`Policy` API, `LeakError`, `GuardedClient`). E1.5 code is not modified.

## 1. Controllers

| ID | Controller | Adapts? | Footprint estimate | Congestion signals | Information |
|---|---|---|---|---|---|
| C0 | native vLLM, no external admission | — | — | — | — |
| C1 | fixed workflow-concurrency limit L | no | — | — | none |
| C1b | E1.5 AIMD on TTFT (reference: best WL-A controller in E1.5) | concurrency | — | TTFT | black |
| C2 | fixed token budget B | no | f̂_app (§2) | — | app |
| C3 | adaptive token budget, black | budget | f̂_black | client: TTFT, ITL, errors | black |
| C3k | adaptive token budget, black + KV | budget | f̂_black × κ | C3's signals + KV usage, preemption, prefix-hit drop | black + engine |
| C4 | adaptive token budget, application-aware | budget | f̂_app | same as C3 | app |
| C5 | adaptive token budget, white (app + KV) | budget | f̂_app × κ | same as C3k | app + engine |
| O1 | per-workload calibrated fixed budget (stationary oracle) | no | f̂_app | — | **diagnostic**: knows the workload |
| O2 | O1's budget, switched at the true transition time (dynamic oracle) | scheduled | f̂_app | — | **diagnostic**: knows the future |

**Contrasts.** C3, C3k, C4 and C5 form a 2 × 2 factorial: application knowledge {no, yes} × engine telemetry {no, yes}. They use **one control law** (§3), with the same parameters, initial budget and tie-breaking. They differ only in which inputs exist.

| Contrast | Measures |
|---|---|
| C4 − C2 | value of adaptation (same estimator) |
| C4 − C3, C5 − C3k | value of application knowledge |
| C3k − C3, C5 − C4 | **marginal value of KV telemetry** (H3), without and with app knowledge |
| C3 − C2 | the practical question "adaptive black-box vs fixed budget". The estimators also differ, so this contrast is reported but not attributed |
| O1 − C2 (stationary), O2 − C2 (dynamic) | regret of the W0-frozen budget (H1) |

The six controllers the brief requires map onto these as follows:

1. native = C0;
2. fixed concurrency = C1;
3. fixed token budget = C2;
4. adaptive black = C3;
5. adaptive application-aware = C4;
6. adaptive white = C5.

C3k and C1b are added: C3k completes the factorial, and C1b carries the strongest E1.5 baseline forward.

## 2. Footprint estimators

The accounting stays E1.5's (a sum of per-workflow peak footprints against a budget, FIFO, at least one workflow when idle). Only the estimator changes.

- **f̂_black(w)** is E1.5's black estimator, unchanged: for the class tag, the max of (prompt + output tokens) over the last 32 completed requests; prior 4,000 until the first response. It sees no workflow structure and no sharing. It lags shifts by up to 32 requests and falls slowly (a running max).
- **f̂_app(w)** uses only what the application knows **before** submitting:
  - `P1`: the planner prompt's token count, from the client-side character count × the tokens-per-character ratio learned from responses (no server call);
  - the number of stages S, and each stage's **declared** `max_tokens` cap m_s;
  - a constant template overhead τ, learned from responses.

  It is computed as

      f̂_app(w) = P1 + Σ_{s<S} m_s + τ + m_S

  This is the verifier's prompt + output under the P2 chain.
  - **Sharing:** if w's documents are already held by an in-flight workflow (the app knows document ids), the shared document tokens are counted once.
  - **What the app does not know:** realized output length (OUT-U), and whether its prefixes survive in the cache.
- **κ (engine correction, C3k and C5 only):** an EWMA (time constant 10 s) of

      measured KV tokens in use  /  Σ_{w in flight} f̂(w)

  clamped to [0.5, 2.0], with κ = 1 without telemetry. It corrects estimate error from sharing, lost reuse, preemption or unknown outputs. This is where telemetry can add value beyond signals.

**Staleness ablation (optional, B03 extension only):** C4-stale uses the E1.5 static class profile, calibrated on W0, instead of f̂_app. It separates profile staleness from budget generalization.

## 3. Adaptive token budget: one control law (AIMD on a token budget)

**State.** Budget B_t in tokens. Initial B_0 = the W0-calibrated C2 budget (adaptive and fixed controllers start from the same point).

**Tick.** Every Δ = 2 s, using requests completed in the last W = 10 s:

1. **Congestion test.** The tick is congested if any available signal exceeds its target:
   - **all adaptive controllers:** p90 TTFT > T_ttft; p90 per-request ITL p50 > T_itl; any request error or HTTP 429/503;
   - **C3k and C5 only:**
     - KV usage > θ_hi;
     - the preemption counter increased;
     - the prefix-cache hit ratio over W fell more than 0.20 below its trailing 60 s mean, only when that mean is ≥ 0.20. This makes the rule meaningless, and therefore inactive, for NR.
2. **Multiplicative decrease.** If congested: B ← max(B_min, β · B). Then no further decrease for one window W (cooldown, to avoid reacting twice to the same evidence).
3. **Additive increase.** If not congested **and the budget is binding** (pending queue non-empty and Σ f̂ ≥ 0.9 B): B ← min(B_max, B + α · F̄), where F̄ is the mean f̂ of the last 16 admitted workflows. A non-binding budget does not grow (no wind-up).
   - **C3k and C5 only:** the increase is also skipped if KV usage > θ_lo (headroom gating).

**Bounds:**

- B_min = one current F̄.
- B_max = 1.0 × the history-known pool for app/white. **Black has no pool knowledge**, so its B_max = 4 × B_0.

**Admission.** FIFO; admit the head while Σ_{in flight} f̂·κ + f̂(head)·κ ≤ B_t. No class priority and no aging (E1.5 B06: priority ≈ no effect; aging harmful under overload).

**Parameters:** α, β, T_ttft, T_itl, θ_hi, θ_lo, Δ, W.

- **From first principles (fixed before any data):** Δ = 2 s, W = 10 s, θ_lo = 0.85, θ_hi = 0.95, and T_ttft, T_itl = the request-level SLO targets from B00 (`workload_definitions.md` §8).
- **Tuned in B03-tune on W0 calibration seeds only:**
  - α ∈ {0.5, 1}, β ∈ {0.7, 0.85}, a 2 × 2 grid, tuned **with C3** and then frozen for C3k, C4 and C5, so the law is identical across information regimes;
  - θ_hi ∈ {0.90, 0.95}, tuned with C5 and frozen for C3k.

## 4. Fixed controllers: calibration on W0 only

| Controller | Grid | Seeds | Selection |
|---|---|---|---|
| C1 (L) | {8, 10, 12, 14, 16, 20} | 801, 802 | max mean goodput; ties broken toward the smaller value |
| C2 (B) | {6, 8, 10, 12, 14, 16, 20, 24} × F̄(W0), with F̄ measured in B00 | 801, 802 | same rule |
| C1b | T_ttft ∈ {1,000, 2,000, 4,000} ms | 801, 802 | same rule |
| O1 (per workload k) | 4 budgets: {0.5, 0.75, 1.0, 1.5} × B_C2 | 821, one seed | max goodput, diagnostic only |

The C2 grid is in units of the W0 footprint, so it reaches budgets well below the KV-anchored values E1.5 tested.

**Tuning budget.** The adaptive controllers get 4 + 2 configurations; the fixed controllers get 6–8. All are tuned only on W0, on calibration seeds. **No controller is re-tuned on any evaluation workload.** Parameters are frozen in the manifest generator before confirmatory data. Fixed baselines are not re-tuned after any evaluation result (brief §7).

## 5. Information-regime enforcement (leakage prevention)

1. **Black and app modes** get a `GuardedClient` that raises on any /metrics or KV-event access (E1.5 mechanism, tested). `ServerView` exists only for C3k and C5. These add a new mode `black+engine`: telemetry without app knowledge.
2. **App knowledge** (stage count, declared caps, document ids) is passed only in app/white modes. In black mode, `WfInfo.est_prompt_tokens` is empty and no document ids are present.
3. **No future information.** The phase schedule, phase id and transition times live in the load generator and are never put in `WfInfo` or `Observation`. Exception: O2, which gets the schedule explicitly and is labeled an oracle. A unit test asserts that the controllers' observable fields contain no phase field.
4. **Hidden output length (OUT-U).** The realized per-stage output length is in the request body (`max_tokens = min_tokens = realized`), sent by the load generator's transport layer. The controller sees only the declared cap of 512 in `WfInfo.out_tokens`. A unit test asserts this.
5. **Tests** extend `tests/test_e15.py` patterns:
   - leak tests for each mode;
   - identical-law tests: with telemetry absent, C5 with κ = 1 and no white signals makes the same decisions as C4 on a recorded trace;
   - the AIMD invariants (no growth when not binding; cooldown).

## 6. What the controllers log (for B04)

Every decision tick appends to `sched_trace.jsonl`:

- B_t and κ;
- each signal's value, its target, and the congested flag;
- in-flight count and Σ f̂;
- the pending queue length.

This lets recovery and oscillation be computed from the controller's own state, not inferred.
