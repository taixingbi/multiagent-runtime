# E2 — Execution Plan

2026-12-08. Status: **E2-P0 complete; stopped at G-E2-P0.** No GPU benchmark or inference workload has run.

## 1. E2-P0 (done, CPU only plus read-only checks)

| Step | Time (ET, measured) | Output |
|---|---|---|
| Read-only infrastructure qualification, both nodes | 07:11:37–07:16 | `docs/e2_infrastructure_report.md`, `results/e2/planning/infra_audit_raw.txt` |
| Literature verification | 07:13–07:16 (interleaved) | `docs/e2_literature_review.md` |
| Planning model, predictions, budget | 07:16–07:18 | `scripts/e2_budget.py`, `results/e2/planning/budget_model.json` |
| Protocol, execution plan, README | 07:18–07:23 | `docs/e2_experimental_protocol.md`, this file |

P0 used no GPU time. The total measured time is in the gate report.

## 2. Decisions needed at G-E2-P0

1. **Replica harmonization** (infrastructure report §4):
   - **H-A (recommended):** a new conda env on gpu-node-2 with vLLM 0.17.1 / torch 2.10.0+cu128 / transformers 4.57.6, running the S-orig launch;
   - **H-B:** a flags-only restart on the existing vLLM 0.34.0;
   - **H-0:** no change.

   H-A and H-B both stop the owner's gpu-node-2 server (started 2026-12-07 20:18) for the duration of E2 and restore it afterwards.
2. **Matrix and budget:** the full plan (§3) or the reduced plan.
3. **Restart permission** for gpu-node-2 only. gpu-node-1 stays on S-orig with no restart.

## 3. Phases after approval

| Phase | Work | GPU | Est. wall | Stop condition |
|---|---|---|---|---|
| P1 implement | `src/e2/` (placement, runtime, two-endpoint client, dual samplers, map-reduce topology, warm modes); runner; analyzer; `tests/test_e2.py`; mock end-to-end | none | ≈ 1.5 h | tests fail |
| P2 harmonize | H-A: create env, install pinned packages, launch S-orig-equivalent on node-2, verify. H-B: restart with flags. Record exact commands | node-2 only (load, no benchmark) | H-A ≈ 30–40 min; H-B ≈ 5 min | install or launch failure → restore owner server, report |
| Freeze | protocol plus any owner amendments, manifests (sha256), committed before V01 | — | 10 min | — |
| V01 validation | protocol §7 | both | 15–20 min | any check fails → stop, report |
| M1–M6 | frozen matrix, preflight before each block | both | full ≈ 2.05 h predicted; reduced ≈ 1.62 h | ≥ 2 failed workflows in a cell, or a hardware or engine error → stop the block, report |
| Analysis | tables, figures, report, recommendation | none | ≈ 1 h | — |
| Restore | node-2: stop the E2 server and relaunch the owner's exact command in the owner's `vllm` env; verify `/v1/models`, block count and the tokenizer probe. node-1 untouched | — | 5–10 min | — |
| Gate | G-E2-P1 report with measured times | — | — | stop for owner |

## 4. GPU budget

The planning model charges each cell's workflows with the E1.6 cost model plus 0.6 s per workflow for cache resets (`budget_model.json`).

| Block | Cells | Workflows | Predicted wall |
|---|---|---|---|
| M1 topology × placement | 21 | 252 | 2,845 s |
| M2 prefix length | 8 | 96 | 1,007 s |
| M3 imbalance / straggler | 6 | 72 | 1,254 s |
| M4 prefill-heavy, k16 | 8 | 96 | 754 s |
| M5 cold / warm | 7 | 84 | 857 s |
| M6 natural | 3 (24 tasks each) | 72 | 667 s (E1.6 natural rate) |
| **Matrix total** | **53 cell × placement runs** | **672** | **7,384 s ≈ 2.05 h** |
| V01 + preflights | | | ≈ 0.4 h |
| **Planned wall** | | | **≈ 2.45 h** |

**How GPU-hours are counted.** E2 reserves **both** GPUs for its whole duration, even while B1 runs leave one idle. The honest charge is therefore wall × 2:
- planned **≈ 4.9 GPU-h reserved**;
- predicted GPU-busy time is lower, **≈ 2.4 GPU-h**.

**Caps proposed for approval:**
- **3.0 h wall / 6.0 reserved GPU-h** for V01 + M1–M6, including a 20% overrun allowance;
- reduced plan (drop M6, M5 warm-both, M2 L = 256 and the k16 cell; 42 cell × placement runs): **≈ 1.62 h matrix wall**, ≈ 2.0 h with V01, ≈ 4.0 reserved GPU-h.

If the cap would be exceeded mid-run, the remaining lowest-priority cells are dropped, in this order:
1. M6;
2. k16;
3. M5 warm-both;
4. M2 L = 256.

Drops are recorded with timestamps.

## 5. Practical success criteria for E2 (the G-E2-P1 deliverable)

E2 succeeds as a **baseline study** whatever the direction of the results, if it delivers:
1. all approved cells run, or explicitly dropped, with 0 unexplained failures;
2. a per-cell placement verdict (multi-GPU beneficial / co-location preferred / unresolved) with wall, GPU-second, energy and redundant-prefill ratios;
3. H1–H8 decided by the pre-registered rules;
4. the §9 dynamic-placement gate decided GO or NO-GO from measured data;
5. node-2 restored to the owner's configuration and verified.

## 6. Constraints carried into every phase

- No tensor parallelism, multi-session, heterogeneous models, AWS or Bedrock, RL or training.
- E1.5s P2, E1.7-Prefix, E1.8-Context and the multi-session candidate stay closed.
- gpu-node-1 stays on S-orig: no restart and no flag change. Cache resets use the existing dev endpoint, as in E1.6–E1.8.
- gpu-node-2: changes only as approved at G-E2-P0, then restored.
- No change to the source repositories (`vllm-serving-wired`, `multiagentfailbench`).
- All E2 traffic uses the wired 10.10.10.x addresses.
- Gold answers stay local.
- Preserve the uncommitted `.gitignore` and raw trace files. Stage only E2 files; never `git add -A`.
- Commit locally; no push without an explicit instruction.
- Report measured times taken from `date`.
