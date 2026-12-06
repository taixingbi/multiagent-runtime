# E1.5s Novelty Analysis

Written 2026-12-05 (P0), from `literature_review.md` (focused review, about 11 papers) and `evidence_review.md`. **No novelty is claimed yet.** This document marks what is prior art, what may be open, and what must be re-checked.

## Prior art: E1.5s claims none of this

| Idea | Prior art |
|---|---|
| Admission control at agent/workflow granularity, outside the engine | MARS, CONCUR, Basin, Robot Fleets |
| AIMD (congestion-control) admission for agents | CONCUR (engine KV signals); Robot Fleets (CONCUR-like heuristic) |
| Adaptive token budgets that switch with load | P-PAS (engine scheduler budget), SGLang adaptive budget |
| Correcting token-length estimates online | DriftSched, Robust KV (DRO, rolling horizon) |
| Client-side black-box control from refusals or latency | Cap-and-Track, Scheduling the Unschedulable |
| Exchanging agent intent and engine state | HEAR |
| Static caps fail or recover slowly under transient overload | Robot Fleets, Cap-and-Track, Basin |

E1.5s's adaptive controllers are therefore **compositions of known mechanisms** (AIMD on a token budget). They are not new algorithms.

## Possibly open: candidate empirical contributions

1. **A controlled information-regime factorial under within-run workload shift.** Identical control logic, varying only what the controller observes, in a 2 × 2 design:
   - application structure: no / yes;
   - engine KV telemetry: no / yes.

   It is evaluated on matched traces with pre-registered transitions. No paper read does this. HEAR comes closest but does not ablate by information source.
2. **A workload-condition map of when KV telemetry is redundant and when it is necessary**, with prediction error (estimated vs measured cache pressure) as the explanatory variable. E1.5 found telemetry redundant in a decode-bound regime. E1.5s would test whether the answer changes when KV binds first or estimates diverge.
3. **Frozen-budget transfer across workload shape dimensions,** each varied one at a time and including equal-token-volume shifts. This tests whether a token budget measures serving pressure. E1.5 evidence suggests it measures KV pressure only. P-PAS fixes its endpoints offline and tests robustness, but on engine budgets and without workflow structure.
4. **Stock vLLM 0.17.1 on one 24 GB GPU with multi-agent dependencies, with per-block KV-event evidence.** Robot Fleets uses the same vLLM version on datacenter GPUs, and is the closest setting.

## Risks to novelty

- **The NeurIPS 2026 "workload-dependent bottleneck shifts" paper** was seen only as a search snippet. It may already answer the condition-map question (contribution 2). **It must be read in full at G-E1.5s-P1**, before P2 claims are framed.
- **Extractor summaries.** Several "not found" verdicts above (for example CONCUR's shift tests) rest on extractor summaries of later sections.
- **Scope of the search.** Systems-venue proceedings and industry blogs (vLLM, SGLang, Anyscale, NVIDIA Dynamo) were not searched systematically.
- **The contribution is empirical.** If the result is "client-observable ITL suffices everywhere", it is a useful negative result, but a modest one.

## Framing rule for the final report

- Claims may be stated only as "in our setting, X; we are not aware of a controlled comparison of Y". They must not be stated as "first".
- The literature check is repeated at G-E1.5s-Final.
