# E1.5s Research Plan: Token-Budget Generalization under Dynamic Workload Shift

Platform 3, `multiagent-runtime`. A supplementary study of E1.5 (E1.5 complete, G-E1.5 PASS, 2026-12-05), not a separate major phase; E2 is not started. Formerly named E1.5s; renamed 2026-12-05 (administrative only, see `naming.md`). Plan written 2026-12-05 (P0).

## Why E1.5s

E1.5 found that client-side admission (a fixed limit, AIMD on TTFT, or a KV-footprint token budget) rescues an overloaded vLLM server. It also found that engine KV telemetry added nothing to its controllers, and that a black-box token budget kept 98% of its gain. All of that was measured on **stationary** workloads, each tuned on its own shape.

The evidence review (`evidence_review.md`) shows:

- **No experiment tested transfer.** A budget frozen on one workload was never evaluated on another.
- **The E1.5 budget tracks KV pressure, not serving pressure.** The same 63,403-token budget held KV at about 0.80 on both WL-A and WL-M. But it admitted about twice as many concurrent workflows on WL-M, and lost to a fixed limit there (0.046 vs 0.136 wf/s; overload-confounded).
- **KV telemetry was redundant because KV never bound** under SLO-respecting controllers. E1.5 did not show that telemetry is redundant in general.

E1.5s asks **when** a fixed token budget suffices, when adaptation is needed, and when engine telemetry adds value beyond what a client or application can observe.

## Research questions

- **RQ1, generalization:** does a token budget calibrated on W0 stay effective on unseen workload shapes?
- **RQ2, adaptation:** does a black-box adaptive budget recover from shifts without engine telemetry?
- **RQ3, value of observability:** under which conditions does KV telemetry add measurable value over application-level and client-observable information?
- **RQ4, adaptation cost:** how much is lost during transitions, and how quickly does each controller recover?

## Hypotheses

All five are unverified; their decision rules are in `experimental_protocol.md` §4.

- **H1:** a W0-calibrated fixed budget does not necessarily generalize.
- **H2:** adaptive black-box control degrades less under shifts than a fixed budget.
- **H3:** KV telemetry adds value under some shifts, particularly where actual cache pressure diverges from token estimates.
- **H4:** the marginal value of telemetry depends on workload characteristics, adaptation delay and prediction error.
- **H5:** under predictable workloads, a simple fixed budget stays competitive.

## Design in one paragraph

- **Reference and grid.** W0 is the three-stage chain with 1,200-word documents and 64-token outputs. Its rate is chosen so admission control is both necessary and sufficient. Fifteen single-dimension variants cover input length, output length, input/output ratio at equal token volume, output-length uncertainty, cross-workflow sharing, no reuse, class mix, rate and burstiness.
- **Fixed controllers.** A fixed limit, the E1.5 AIMD and a fixed token budget are calibrated on W0 only. They are evaluated on every variant (B01) against a per-workload oracle.
- **Adaptive controllers.** A 2 × 2 factorial of adaptive token-budget controllers uses one AIMD law: application knowledge {no, yes} × KV telemetry {no, yes}. It isolates the marginal value of each information source (B03).
- **Dynamic schedules.** Nine schedules switch workload shape within a run without resetting controllers, for recovery analysis (B02/B04).
- **KV-bound regime.** A halved KV pool tests H3 where KV binds before decode (B05).

Details: `workload_definitions.md`, `controller_design.md`, `experimental_protocol.md`.

## Stage gates

| Gate | Needs | Status |
|---|---|---|
| G-E1.5s-P0 | evidence review, literature review, novelty analysis, frozen protocol, GPU estimate | **awaiting approval** (`gate_report.md`) |
| G-E1.5s-P1 | B00, B01-cal, B01-orc, B01; H1 verdict; B02 scope decision by a pre-registered rule | — |
| G-E1.5s-P2 | B03, B02/B04, B05; H2–H5; workload-condition map | — |
| G-E1.5s-Final | statistics, report, literature re-check, S-orig restored, E1/E1.5 untouched | — |

Each gate depends on experimental integrity, not on positive findings.

## Resources

| Plan | GPU run time | Wall clock |
|---|---|---|
| Lean | ≈ 52 GPU-h | ≈ 2.4 days |
| Core | ≈ 72 GPU-h | ≈ 3.3 days |
| Full | ≈ 87 GPU-h | ≈ 4 days |

- All on gpu-node-1. P1 alone takes 22–30 GPU-h.
- Before any GPU work: about one working session of CPU work (instrumentation, tests, manifests, telemetry validation on E1.5 data).
- No AWS or Bedrock; no RL; no new topologies; no E2; nothing pushed.

## Deliverables

All under `docs/e1_5s/`:

- written at P0: `research_plan.md`, `evidence_review.md`, `literature_review.md`, `novelty_analysis.md`, `experimental_protocol.md`, `workload_definitions.md`, `controller_design.md`;
- living documents, started at P0: `gate_report.md`, `final_report.md` (skeleton), `decisions.md`, `progress.md`.

Raw data will go to `results/e1_5s/` and manifests to `configs/e1_5s/`.
