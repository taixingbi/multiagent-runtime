# E1.5s Final Report: Token-Budget Generalization under Dynamic Workload Shift

**Status: closed at G-E1.5s-P1 (2026-12-07).** P1 is complete. P2 (sections 4–7, and RQ2–RQ4 / H2–H5) was **deferred by the research owner**, not completed or failed. Those sections stay empty by design, and their hypotheses are untested.

## Summary

| Question | Answer | Tier | Evidence |
|---|---|---|---|
| RQ1 / H1: does a W0-calibrated fixed budget generalize? | **No, not everywhere: H1 supported, narrowly.** Regret ≥ 0.10 with CI excluding 0 on OUT-L, EQ-P, EQ-D; after Holm (15 contrasts) only EQ-P (0.101, p_Holm = 0.019). Optimal budgets point both ways: EQ-P wants 0.5×, decode-heavy shapes 1.5× | M (n = 3 seeds) | §3; `tables/b01.json` |
| RQ2 / H2: does adaptive black-box control recover from shifts? | **not tested: P2 deferred by owner** | | |
| RQ3 / H3: when does KV telemetry add value? | **not tested: P2 deferred by owner** | | |
| H4: what drives the value of telemetry? | **not tested: P2 deferred by owner** | | |
| H5: does a simple budget suffice under predictable workloads? | **not tested: P2 deferred by owner** | | |
| RQ4: adaptation cost and recovery time | **not tested: P2 deferred by owner** | | |

## 1. Starting point (from `evidence_review.md`)

- **The E1.5 token budget counts KV footprint only.** It holds KV pressure constant across shapes, but not admitted concurrency or decode pressure.
- **No earlier experiment tested transfer or within-run shift.**

## 2. Calibration on W0 (B00, B01-cal)

- **Isolated baselines** (B00, 12 shapes × 2 seeds): W0 median 4.36 s, so the SLO is 17.4 s. Request targets are TTFT 438 ms and ITL 80 ms; F_W0 = 2,091 tokens.
- **λ0 pilot** (W0, seed 801), attainment native / fixed L=16: 1.1 → 0.845 / 0.856; 1.2 → 0.639 / 0.698. No rate met both conditions, so the fallback rule gave **λ0 = 1.1 wf/s** (E16-D09).
- **Frozen controllers** (B01-cal, seeds 801–802, rule: max mean goodput):
  - C1 L = 20 (attainment 0.834);
  - C2 B = 50,192 = 24 × F_W0 (0.866);
  - C1b T_ttft = 2,000 ms (0.785).
- **Grid edge** (E16-D11): C1 and C2 were both chosen at the upper edge, so on W0 they constrain admission only lightly.
- **Telemetry** (G-T2): prefix-cache counters fail validation and are dropped (E16-D08). The KV gauge lag of ≤ 0.85 s passes (E16-D09).

## 3. Frozen-budget generalization (B01)

237 runs; 16 workloads × {C0, C1, C1b, C2} plus O1 on 15 workloads; seeds 831–833; all OK. The full table and H1 / B02 analysis are in `gate_report.md` § G-E1.5s-P1.

- **H1 supported, narrowly.**
  - Regret O1 − C2 ≥ 0.10 with both intervals excluding 0: OUT-L +0.124, EQ-P +0.101, EQ-D +0.106.
  - With Holm across the 15 regret contrasts, EQ-P alone remains (p_Holm = 0.019).
  - OUT-M (+0.109) and OUT-U (+0.160) have large means but wide intervals.
  - Regret is ≈ 0 on IN-S, IN-L, SH-50, SH-90, MIX-50, R-0.6, R-1.3 and B-3.
- **Direction.** Prefill-heavy EQ-P is best at half the budget, because fewer concurrent long prefills shorten the tail. Decode-heavy shapes are best at 1.5×. No single W0-calibrated value fits both.
- **C2 vs C1.**
  - The KV-token budget beats the count limit on long-context shapes: IN-L +0.05, and IN-S / MIX-50 +0.23, mostly one seed.
  - It loses on bursts (B-3 −0.08, B-5 −0.12) and on OUT-L (−0.10). Every seed agrees on those three.
- **Admission control vs native:** up to +0.37 (B-3), and large wherever the workload overloads the engine.
- **KV peak ≤ 0.63** under C2 everywhere. Decode and prefill contention, not KV capacity, binds in S-obs.
- **B02 scope: full/core** (protocol §8).

## 4. Adaptive controllers on stationary workloads (B03)

## 5. Dynamic shifts and recovery (B02, B04)

## 6. KV-bound regime and the value of observability (B05)

## 7. Workload-condition map

## 8. Statistics

## 9. Negative results and limitations

- **Token-volume matching did not equalize load (P1).** Decode-heavy and independent-stage workloads (OUT-M, OUT-L, EQ-D, OUT-U, NR) and R-1.3 are overloaded under every controller, oracle included. Their contrasts sit at low attainment.
- **Calibration at the grid edge** for C1 and C2 (E16-D11).
- **n = 3 seeds.** Only the tightest contrasts survive Holm.
- **O1 uses a single oracle seed.**
- **The NeurIPS MLForSys'26 bottleneck-shift paper could not be read** (no public text). No claim relies on it.

## 10. Novelty, re-checked

## 11. Implications for E2

## 12. Reproducibility

## 13. Gate G-E1.5s-Final
