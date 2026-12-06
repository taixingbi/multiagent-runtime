# E1.5s Final Report: Token-Budget Generalization under Dynamic Workload Shift

**Status: skeleton (P0).** Sections are filled in as blocks complete. No results yet.

## Summary

| Question | Answer | Tier | Evidence |
|---|---|---|---|
| RQ1 / H1: does a W0-calibrated fixed budget generalize? | pending (B01) | | |
| RQ2 / H2: does adaptive black-box control recover from shifts? | pending (B03, B02) | | |
| RQ3 / H3: when does KV telemetry add value? | pending (B03, B05) | | |
| H4: what drives the value of telemetry? | pending | | |
| H5: does a simple budget suffice under predictable workloads? | pending | | |
| RQ4: adaptation cost and recovery time | pending (B04) | | |

## 1. Starting point (from `evidence_review.md`)

- **The E1.5 token budget counts KV footprint only.** It holds KV pressure constant across shapes, but not admitted concurrency or decode pressure.
- **No earlier experiment tested transfer or within-run shift.**

## 2. Calibration on W0 (B00, B01-cal)

## 3. Frozen-budget generalization (B01)

## 4. Adaptive controllers on stationary workloads (B03)

## 5. Dynamic shifts and recovery (B02, B04)

## 6. KV-bound regime and the value of observability (B05)

## 7. Workload-condition map

## 8. Statistics

## 9. Negative results and limitations

## 10. Novelty, re-checked

## 11. Implications for E2

## 12. Reproducibility

## 13. Gate G-E1.5s-Final
