# E1.5s Gate Report

## G-E1.5s-P0: Planning (2026-12-05, CPU only)

**Status: ready for review. Awaiting approval. No GPU work has started.** The GPU is idle on S-orig, which was restored at the end of E1.5.

| Criterion | Status | Evidence |
|---|---|---|
| E1 and E1.5 evidence reviewed | done | `evidence_review.md` |
| Token-budget implementation verified | done: a KV-footprint sum against a budget; static profile (app/white) or lagged max (black); fixed-output lengths | `evidence_review.md` §1 |
| Calibration procedure verified | done: a 2-point KV-anchored grid, one pilot seed per workload, same shape as evaluation; both workloads chose 63,403 tokens | §2–3 |
| Prior cross-workload tests | none; incidental WL-A/WL-M evidence only | §4–5 |
| Literature review | done (focused: 11 papers, depth tagged); NeurIPS 2026 bottleneck-shift paper still to read in full | `literature_review.md` |
| Research gaps / novelty | candidates identified; **no claim made** | `novelty_analysis.md` |
| Workloads defined | 16 stationary, 9 dynamic, 2 KV-bound; seeds; SLO rule | `workload_definitions.md` |
| Controllers defined | 6 required + AIMD reference + C3k for the 2 × 2 + 2 oracles; one adaptive law; leakage rules | `controller_design.md` |
| Protocol frozen | **draft**; becomes frozen on approval | `experimental_protocol.md` |
| GPU estimate | lean ≈ 52 GPU-h, core ≈ 72 GPU-h, full ≈ 87 GPU-h; P1 alone 22–30 GPU-h | protocol §9 |

### Decisions needed from the owner

1. **Approve the protocol and choose the plan size:** lean, core or full.
2. **Approve B05's serving intervention:** restarts into S-cap-050 (an E1.5-validated mode) and back.
   - If not approved, H3 can only be tested where KV does not bind first, which E1.5 already suggests is redundant.
3. **Approve P1 GPU work:** B00 → B01, about 1–1.4 days. P2 then proceeds only after the G-E1.5s-P1 report, under the pre-registered B02-scope rule.
4. **Optional:** escalate to 5 seeds for primary contrasts whose CI straddles a decision threshold. This is disclosed as sequential testing, and is off by default.

### Before any GPU run (on approval)

The B00-I CPU work comes first:

- instrumentation I1–I11;
- tests;
- manifest generator with sha freeze;
- mock dry run;
- G-T2 prefix-counter validation on E1.5 raw data.

## G-E1.5s-P1: Generalization (2026-12-07, report written after B01)

**Status: reviewed by the owner on 2026-12-07; P2 deferred (see below).** P1 used ≈ 30.6 GPU-h: B00 1.7 h, B01-cal 2.8 h, B01-orc 5.2 h, B01 21.0 h. All 367 runs are OK: 36 + 34 + 60 + 237, with 0 failures and 0 retries. The server is idle on gpu-node-1 in S-obs. S-orig is restored at Final (block R), per protocol §2. Nothing was pushed, and E1/E1.5 were not touched.

### Integrity checklist

| Item | Result |
|---|---|
| Data separation | calibration 801–802, oracle 821, confirm 831–833, isolated 861–862; no pooling |
| Freezing | λ0, SLOs, C1/C2/C1b parameters and O1 budgets were frozen in manifests (sha256 in `configs/e1_5s/manifest_index.json`) before the data that uses them was collected |
| Matched workloads | every controller in a cell replays the same trace (trace_sha per run) |
| Telemetry validation | G-T2: prefix-cache counters FAIL, so the signal was dropped (E16-D08). The KV gauge lag of ≤ 0.85 s PASSES, with a saturation caveat (E16-D09) |
| No retuning on evaluation data | none; one analysis-code fix (MIX-50 SLO lookup, E16-D13) changed no rule or data |
| Negative results kept | yes; see "Weaknesses" below |
| Rename E1.6 → E1.5s | administrative; validated byte-identical (E16-D10, D12, `naming.md`) |

### Frozen values

- **Rate and SLOs:** λ0 = 1.1 wf/s by the fallback rule, since no rate met both pilot conditions. The W0 SLO is 17.4 s.
- **Fixed controllers:** C1 L = 20; C2 B = 50,192 tokens (24 × F_W0); C1b T_ttft = 2,000 ms.
- **Calibration edge:** C1 and C2 were both selected at the upper edge of their grids (E16-D11). On W0 they are only lightly constraining.

### B01 results (attainment, mean of 3 seeds)

| Workload | C0 native | C1 L=20 | C1b AIMD | C2 budget | O1 oracle | Regret O1−C2 (t95) |
|---|---|---|---|---|---|---|
| W0 | 0.758 | 0.868 | 0.814 | 0.862 | — | — |
| IN-S | 0.582 | 0.376 | 0.480 | 0.607 | 0.605 | −0.002 (−0.03, +0.03) |
| IN-L | 0.653 | 0.905 | 0.956 | 0.954 | 0.956 | +0.002 (−0.01, +0.01) |
| OUT-M | 0.075 | 0.327 | 0.193 | 0.314 | 0.423 | +0.109 (−0.04, +0.25) |
| OUT-L | 0.094 | 0.342 | 0.204 | 0.245 | 0.369 | **+0.124 (+0.08, +0.17)** |
| EQ-P | 0.815 | 0.815 | 0.813 | 0.815 | 0.915 | **+0.101 (+0.09, +0.12)** |
| EQ-D | 0.106 | 0.218 | 0.133 | 0.232 | 0.338 | **+0.106 (+0.08, +0.14)** |
| OUT-U | 0.249 | 0.380 | 0.264 | 0.252 | 0.412 | +0.160 (−0.19, +0.51) |
| SH-50 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0 |
| SH-90 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0 |
| NR | 0.019 | 0.023 | 0.053 | 0.022 | 0.062 | +0.040 (+0.04, +0.05) |
| MIX-50 | 0.571 | 0.430 | 0.502 | 0.659 | 0.660 | +0.001 (−0.25, +0.25) |
| R-0.6 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0 |
| R-1.3 | 0.019 | 0.081 | 0.080 | 0.082 | 0.084 | +0.002 (−0.04, +0.04) |
| B-3 | 0.000 | 0.449 | 0.402 | 0.371 | 0.373 | +0.001 (−0.01, +0.02) |
| B-5 | 0.000 | 0.399 | 0.342 | 0.280 | 0.358 | +0.078 (−0.01, +0.17) |

Sources: `results/e1_5s/tables/b01.json`, `scripts/e15s_b01.py`. Under C2, peak KV usage is ≤ 0.63 on every workload.

### H1 verdict (protocol §4): **supported, narrowly**

- **Pre-registered rule:** some single-dimension workload has regret ≥ 0.10 with the CI excluding 0. OUT-L, EQ-P and EQ-D meet it with both the bootstrap and t intervals.
- **Holm correction** (protocol §4; 15 regret contrasts, paired t, df = 2):
  - EQ-P meets the rule with Holm-adjusted p = 0.019 and regret 0.101 (per-seed 0.108, 0.099, 0.095).
  - EQ-D (p_Holm = 0.052) and OUT-L (0.084) meet the magnitude but miss corrected significance.
  - NR is significant (0.015) but below the magnitude, at regret 0.040.
- **So H1 rests on one workload after correction.** A W0-calibrated fixed budget left about 10 points of attainment on the table on EQ-P, and probably on OUT-L and EQ-D as well.
- **Regret points both ways:**
  - On EQ-P, prefill-heavy with 2,400-word documents and 16-token outputs, the oracle prefers half the budget (25,096). Admitting fewer long prefills at once cuts the latency tail (p90 7.5 s vs 11.4 s).
  - On OUT-L, EQ-D and OUT-U, decode-heavy, the oracle prefers 1.5×.
  - So no single fixed value fits all shapes. The EQ-P regret is also robust to the calibration-edge caveat: a larger W0-calibrated C2 would only increase it.
- **Applies to:** the fixed budget, its W0 calibration, and these 16 workloads at λ0 = 1.1 on S-obs. It says nothing yet about adaptive controllers (H2) or telemetry (H3).

### B02 scope (protocol §8): **full/core**

- Regret ≥ 0.10 holds on 5 workloads (OUT-M, OUT-L, EQ-P, EQ-D, OUT-U).
- |C2 − C1| ≥ 0.10 holds on IN-S, OUT-U, MIX-50 and B-5.
- So B02 runs at full/core scope, not the reduced S1 + S7 set.

### Exploratory observations (not primary contrasts; no Holm)

1. **Admission control matters most under overload.** C2 − C0 gains:

   | Workload | C2 − C0 | Note |
   |---|---|---|
   | B-3 | +0.37 | native: every workflow over SLO; min latency 69 s vs 17.4 s SLO |
   | B-5 | +0.28 | |
   | OUT-M | +0.24 | |
   | OUT-L | +0.15 | |
   | EQ-D | +0.13 | |
   | MIX-50 | +0.09 | |
   | R-1.3 | +0.06 | |

2. **Token budget (C2) vs count limit (C1): no uniform winner.**
   - C1 is better on bursts (B-3 −0.08, B-5 −0.12, every seed) and OUT-L (−0.10, every seed).
   - C2 is better on IN-L (+0.05) and EQ-D (+0.015).
   - On IN-S and MIX-50, C2 is better by +0.23, driven by seed 832 (+0.53, +0.52). The other seeds show +0.07–0.10.
   - Reading: a budget in KV tokens counts long-context workflows as more expensive (a gain on IN-S, IN-L and MIX-50). It also admits more decode-heavy work per unit budget than L = 20, which costs on OUT-L.
3. **AIMD on TTFT (C1b) trails C2** on IN-S, OUT-M, OUT-L, EQ-D and MIX-50 (−0.04 to −0.16). It is better only on NR (+0.03).
4. **KV never binds in S-obs at these rates.** Peak KV is ≤ 0.63, while ITL and prefill/decode throughput track attainment. This is the E1.5 finding again: decode/prefill contention binds first. Telemetry (H3) is therefore tested where KV binds, in B05 (S-cap-050), as planned.

### Weaknesses and caveats the owner should weigh

1. **Token-volume matching did not equalize load.**
   - At matched rates, the decode-heavy and independent-stage workloads are overloaded under every controller, the oracle included: OUT-M ≤ 0.42, OUT-L ≤ 0.37, EQ-D ≤ 0.34, OUT-U ≤ 0.41, NR ≤ 0.06, R-1.3 ≤ 0.08.
   - On those cells, "generalization" is measured at the floor of attainment, where the contrasts are partly about overload management, not budget fit.
   - The protocol stays as frozen. B02 transitions into these shapes, such as S-OUT, will enter overload regimes where recovery criteria may never be met. Results will be reported as found.
2. **Calibration edge** (E16-D11). C1 and C2 are lightly constraining on W0. A wider W0 grid might lower regret on the decode-heavy cells, but not on EQ-P.
3. **Statistics.** With n = 3 seeds, bootstrap intervals are coarse (10 distinct resamples) and t intervals wide. Only the tightest contrasts survive Holm.
4. **O1 came from a single seed (821).** That was by design; it may understate the true oracle.
5. **Literature:**
   - The NeurIPS 2026 bottleneck-shift paper is a MLForSys'26 workshop paper (Gupta, Teje, Nahrstedt; MONET group, UIUC). It **could not be read**: no preprint or proceedings text is public. Its claims cannot be cited or compared, and P2 framing must not rely on it. If the owner can supply a PDF, it is read before P2 claims are framed.
   - Related and readable: Chang et al., arXiv 2608.15127, "From LLM Inference to Agentic Workloads" (AgentSysBench). It reports shifting bottlenecks across requests, models and deployments, and argues for "online, per-request adaptation, not static profiling". Per a partial read (verbatim through §3, the rest via a summary), it does **not** evaluate admission control, token budgets or controllers under within-run shifts. The E1.5s contrasts remain novel relative to it.

### Decisions needed from the owner

1. **Approve P2** under the approved core plan: adaptive controllers C3, C3k, C4, C5 and O2, without the prefix-hit signal; then B03-tune → B03 → B02/B04 (full/core scope by rule) → B05 (S-cap-050 restart approved) → Final.
   - About 409 runs remain, ≈ 38–42 GPU-h at the observed 5.3 min per stationary run and ≈ 8 min per dynamic run.
   - C3–C5 implementation and tests are CPU work, about 2–3 h, before B03-tune.
2. **Optional, not in the approved plan:** a W0 calibration-grid extension (C1 L ∈ {24, 28, 32}; C2 ∈ {28, 32} × F_W0; 10 runs, ≈ 1 h) to bracket the W0 optimum.
   - If approved, it must run **before** B02/B03 and would re-freeze C1/C2. B01 contrasts would then be reported for both frozen settings, with the original as primary.
   - Default: not run; the edge caveat is reported instead.
3. **Optional:** supply the MLForSys'26 paper PDF.

## G-E1.5s-P2: Adaptation and observability

**Status: DEFERRED by the research owner (2026-12-07 ≈07:20 ET).** P2 was not started: no P2 code, runs or partial results exist. Also not run, by owner instruction: the optional W0 calibration-grid extension. E1.5s stops at the completed G-E1.5s-P1 gate; its 367 runs, reports and conclusions stand as they are. P2 is neither completed nor failed. S-orig was restored and verified (block R brought forward; `results/e1_5s/preflight/R_restore_S-orig.json`).

## G-E1.5s-Final

Not held: E1.5s ends at G-E1.5s-P1 with P2 deferred by the owner. The Final gate's applicable items are done: S-orig restored and verified; E1/E1.5 untouched; nothing pushed.
