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

## G-E1.5s-P1: Generalization

Not started.

## G-E1.5s-P2: Adaptation and observability

Not started.

## G-E1.5s-Final

Not started.
