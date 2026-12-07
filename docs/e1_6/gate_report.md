# E1.6 Gate Report

## G-E1.6-P0: Planning (2026-12-07, CPU only)

**Status: APPROVED by the owner 2026-12-07 (T16-D08):** P1, the full B01–B04 core matrix (no trims), B05 conditional, plus an exploratory T4 pilot. The GPU is idle on S-orig, restored at the E1.5s close-out.

### Deliverables

| Item | Where |
|---|---|
| Research plan, RQs, hypotheses H1–H6 | `research_plan.md` |
| Proposed architecture: reuse table, topologies, records, derived metrics | `topology_design.md` |
| Experimental matrix, controls, decision rules, pilot, measurement limits, run and GPU estimate | `experimental_protocol.md` |
| Literature overlap | `literature_review.md` |
| Decisions | `decisions.md` (T16-D01–D07) |
| Code | `src/e16/prompts.py`, `src/e16/topology.py`, `scripts/e16_run.py`, `tests/test_e16.py` (17 tests, mock only) |

### Summary for the owner

- **Architecture.** E1's agents (MAFB v1 P/E/V), layouts, streaming client, tasks, evaluator and samplers are reused unchanged. One new module generalises the layouts to a workflow history and runs:
  - T1 sequential;
  - T2 fork-join (k branches; decompose or redundant; shared or partitioned context);
  - T3 fixed-n loops.

  Per-request and per-workflow records include the critical path, depth, in-flight count and token totals. Workflows run strictly one at a time, each on a cold cache.
- **Matrix (compact).**
  - B00 is validation plus a pilot: 17 short runs.
  - B01–B04 is 63 runs: matched comparison, fan-out k ∈ {2, 4, 8} at two work points, loop n ∈ {1, 2, 3} × layout {P0, P3}, and context sharing.
  - B05 (conditional) is 3 runs of 120 real tasks with quality.
  - T4 is excluded unless B01–B03 justify it.
- **Estimate.** Core ≈ 80 runs, ≈ 5.5–6 GPU-h. With B05, 83 runs, ≈ 7–7.5 GPU-h. B00-I CPU work ≈ 2 h.
- **Literature overlap.**
  - MAServeBench (Oct 2026) already defines fork-join and loop templates and measures them in *multi-session* serving with natural workflows.
  - Skeleton-of-Thought already shows batched parallel decoding cuts latency on one GPU.
  - E1.6's contribution is therefore **quantitative and modest**: a single-session isolation of structure from work, width and iteration sweeps, critical-path and Amdahl decomposition, layout-dependent loop reuse, and a natural-workflow and quality cross-check.
- **Expected results** (pre-registered predictions; any of them may fail):
  - parallel fan-out cuts latency to ≈ 0.4–0.5× at matched work, while GPU work per workflow barely changes;
  - loops are slower than a chain at matched work;
  - KV never binds in one session;
  - loop reuse depends on layout.
- **Measurement limits that matter.**
  - nvidia-smi utilization is a kernel-busy fraction, not occupancy.
  - The KV gauge is polled every 0.25 s.
  - Prefix reuse comes from client-side `cached_tokens`; the engine counters failed validation in E1.5s.
  - Quality has low power at n = 120.
  - max-model-len 4,096 bounds loop depth.

### Decisions needed from the owner

1. **Approve P1 (B00-I + B00):** about 2 h CPU, then about 45 min GPU on S-orig, with no restart. I would stop at G-E1.6-P1 with the pilot report and the frozen matrix, or continue into B01–B04 if you approve that too.
2. **Approve or trim the core matrix** (B01–B04, 63 runs, ≈ 5 GPU-h). Possible trims:
   - drop the D-light point (−12 runs);
   - drop P2 from B04 (−6 runs).
3. **B05 (natural regime, real tasks, quality):** approve now as conditional on G-E1.6-P2, or decide at that gate.

### Not done, by scope

- No GPU run.
- No change to E1, E1.5 or E1.5s results.
- No push, no E2, no Bedrock.

## G-E1.6-P1

Not started.
