# Gate G-E1.5A: Characterization Review (B00–B04)

Written 2026-12-05, after B04 completed (03:52 ET) and before any B05 tuning or confirmatory data. Tiers follow protocol §5 (M measured, D derived, I inferred). All numbers come from frozen confirmatory manifests: B01_confirm (51 runs), B02 (75), B03 (72) and B04 (30), with 228 runs, 0 failed, and 0 KV-event sequence gaps.

## 1. Is the capacity cliff reproducible?

**Yes.** On S-obs (4,662 blocks, 74,592 tokens), WL-A steady-state throughput is flat at about 0.85 workflows/s up to c = 20, then falls to 0.41 at c ≥ 24. All 3 seeds behave the same at every point (B01_confirm). WL-B and WL-C show the same shape at higher c: the onset is 28–34 for WL-B and 38 for WL-C (tier M). E1's single-wave runs (H1b) reach makespan throughput 0.46 / 0.41 at c = 24 / 32. The sustained closed loop is 0.41 at both, so H1b's amplification claim is **not supported**: the two are within 10% at c = 32 (tier M).

## 2. Evidence for or against the causal explanation (H1, H1a)

**H1 supported (E15-D17).** The cliff onset was moved by intervening on KV capacity and per-workflow footprint, against predictions registered before the data:

| Arm | Pool (blocks) | Predicted c* | Measured c* (throughput rule / eviction rule) |
|---|---|---|---|
| 0.5× pool | 2,331 | 10.5 | 11 / 11 |
| 0.75× pool | 3,496 | 16 | 17 / 15 |
| 1.0× pool | 4,662 | 21 | 21 / 21 |
| ≈1.6× pool | 7,420 | 34 | 34 / 34 |
| 600-word documents | 4,662 | 65 | 60 / 60 |

Every onset is within ±8% of its prediction and rises monotonically with pool size (tier D). E15-D15 did not define "onset" operationally; the two rules were written after the data and both are reported.

**H1a supported (tier D).** Above the onset, the dependent requests' parent prefixes are evicted before reuse. At c = 24 and above, the eviction rule counts 432 of 432 dependent prefixes evicted and cached fraction falls from 0.624 to 0.023. Preemptions are few: 17–32 per run against hundreds of prefix evictions. So most of the lost throughput comes from recomputing evicted, finished parent prefixes, not from preempting running requests. The causal attribution of lost throughput is tier I.

## 3. Does agent dependency information have predictive value? (H2, H2a)

- **H2 rejected as stated (E15-D20).** In B03, dependency delay of 0–10 s evicted no parent prefix at any pressure: survival 1.000, 0 of 2,808 evicted. In a closed loop a waiting workflow keeps its slot and adds no competing demand. Delay alone does not threaten retention; concurrent footprint does.
- **H2a supported (`results/e1_5/tables/h2a.json`).** A logistic model predicts per-request parent-prefix eviction. The data are 8,172 dependent requests (4,644 evicted) from the 35 confirmatory runs with evictions, scored by leave-one-run-out AUC:
  - request-level features alone: AUC 0.761;
  - adding workflow features: AUC 0.919, a gain of +0.158 against a threshold of 0.05.
- **Single-feature gains:**
  - parent's age at child submission: +0.061;
  - stage: +0.040;
  - shared-prefix length: +0.040;
  - parent-to-child gap: −0.000, which agrees with H2's rejection.
- **WL-I contrast (B03, tier M).** Matched independent requests reach about half of WL-A's throughput: 0.41 vs 0.85 workflows/s at c = 16–20, with cached fraction 0.023 vs 0.624. The dependency structure is what makes the reuse, and the capacity, possible.

## 4. Are resource-isolation problems reproducible? (B04)

**Yes; the cause is decode batching, not KV eviction (tier M; `results/e1_5/tables/slo.json`).**

- **Isolated baselines (c = 1, 3 runs each):** median workflow latency is 4.76 s for the long class and 4.11 s for the short class. The SLOs are 4 × these: 19.0 s long and 16.5 s short.
- **Mixed with long workflows, the short class loses its advantage almost completely.** At c = 16 with 25% short slots, short p50 is 16.4 s and long p50 is 16.5 s. At c = 24 with 25% short, they are 23.2 s and 23.3 s, and short-class SLO attainment is 0%.
- **These runs have no prefix evictions and no preemptions.** That holds for every B04 point, even at peak KV 0.92.
- **Interpretation (tier I):** every request shares the decode batch, and per-token time grows with in-flight work, so short workflows inherit the long workflows' load. A short-class SLO can be protected only by limiting or ordering admission.

## 5. Which observations are specific to multi-agent workflows?

1. **The capacity unit is the workflow, not the request.** The cliff happens at c* ≈ pool / F, where F is the footprint of a whole workflow (its last stage's prompt plus output), because each child prompt extends its parent's cached prefix. Request-level admission would count this footprint up to three times.
2. **The reuse value is large and structural.** It doubles throughput compared with matched independent requests (WL-I), and it collapses abruptly once concurrent footprint exceeds the pool.
3. **Eviction risk is predictable from workflow state** (stage, parent age, shared-prefix length) far better than from request size and arrival (H2a). **Dependency delay by itself is not a factor** (H2).

Class interference (§4) is a generic serving problem; it is not specific to multi-agent workloads.

## Mechanisms kept and dropped for B05

- **Kept.** A workflow-level footprint budget against the pool (H1), and short-class priority with aging (B04).
- **Dropped.**
  - A delay-aware or "retain the parent during the gap" mechanism: H2 was rejected.
  - Reliance on synchronized-wave smoothing: H1b not supported.
- **Deviation.** The authorization says to complete B00–B04 before implementing a new scheduler. The draft `workflow_aware` policy was committed at 03:29 ET, while B04 was running and before its data was analysed. It used only B02/B03 findings. B04's findings confirm the class-priority component and change nothing in its design. The policy is frozen as committed (`3709905`); only its parameters are tuned in B05, on pilot seeds.

## Acceptance criteria for B05 (frozen here, before any B05 tuning data)

- **Primary metrics, per workload (WL-A open loop; WL-M with 50% short):**
  - **goodput:** workflows completed within their class SLO (long 19.0 s, short 16.5 s), per second of the 240 s offered period. Rejected and incomplete workflows count as failures;
  - **short-class p95 workflow latency** (WL-M only).
- **Comparison.** `workflow_aware` is compared with the **best tuned baseline** among fixed-limit, token-budget, KV-threshold and AIMD. Each baseline is chosen per workload by its pilot-seed goodput. Native is reported as context.
- **Acceptance:** `workflow_aware` is accepted on a workload if both of these hold:
  - goodput gain ≥ 10% vs the best baseline, **or** short-class p95 reduction ≥ 20% (WL-M), with the paired-bootstrap 95% CI over seeds excluding 0;
  - no class starved: every class's completion rate is ≥ 90% of its native completion rate, and no workflow waits longer than the drain cap through aging.
- **Reporting.** A failure is reported as a negative result. It does not fail the gate (protocol §11).
- **Tuning budget, equal for every tunable policy:** 2 parameter values × 2 workloads, on pilot seeds disjoint from confirmatory seeds. The values come from first principles and B01–B04, before seeing any tuning data:
  - fixed limit L: {16, 20};
  - token budget B: {0.85, 1.0} × pool;
  - KV threshold θ: {0.80, 0.90};
  - AIMD TTFT target: {1,000, 2,000} ms;
  - `workflow_aware` η: {0.85, 1.0}, with age_s = 20 s and white mode kv_hi = 0.95.

## Gate verdict

**PASS.** All five required questions are answered with frozen confirmatory data. The B05 acceptance criteria are frozen above. Unsupported mechanisms (delay-aware retention, wave smoothing) are dropped.
