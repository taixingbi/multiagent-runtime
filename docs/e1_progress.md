# E1 Progress — Platform 3 (Multi-Agent Runtime)

Tracks E1 blocks only. External workloads that share gpu-node-1 are resource constraints and are not tracked here (see `docs/e1_execution_plan.md`). Times are ET.

| Block | Status | Start (ET) | End (ET) | Notes |
|---|---|---|---|---|
| B01 | done | 2026-12-04 10:25 | 2026-12-04 10:36 ET | Literature verified (18 arXiv abstracts + vLLM APC design doc); environment recorded; gap matrix |
| B02 | done | 2026-12-04 13:30 | 2026-12-04 15:28 ET | APC phase B02b + no-cache phase B02c (rows below) |
| B03 | done | 2026-12-04 10:37 | 2026-12-04 10:44 ET | Workloads W1–W6, layouts P0–P3, trace schema, APC simulator, mock backend; 9 tests pass |
| M0 | done | 2026-12-04 11:02 | 2026-12-04 11:04 ET | Standalone repo created (history kept, no remote), data copied + verified, plan rev 2, E-D04/E-D05 |
| C1 | done | 2026-12-04 11:05 | 2026-12-04 11:08 ET | MAFB v1 Planner/Executor/Verifier reused (vendored, pinned, ported logic); P0 = MAFB build_context; E-D05/E-D06; 13 tests; lint clean |
| C2 | done | 2026-12-04 11:09 | 2026-12-04 11:13 ET | 7 frozen manifests (68 runs, ~4.8k requests), run_block.py (resumable, mode-checked), preflight.py P1–P6; mock execution of all 68 runs OK; sampling pins E-D07; preflight BLOCKED only on P1 (gpu-node-1 occupied by an external workload) |
| C3 | done | 2026-12-04 11:14 | 2026-12-04 11:18 ET | aggregate.py (scoring, run tables, program-level ledger/manifest), stats.py, figures.py (10 of 14 figures from tables + CSV table views), metrics time-series poller, mock follows server mode, metrics registry draft; 15 tests |
| D1 | done | 2026-12-04 11:25 | 2026-12-04 11:27 ET | Documentation: Platform 3 independence (README, plan rev 3, E-D09); external GPU occupancy moved to resource-only config; no change to science, manifests or results |
| — | idle | 2026-12-04 11:47 | 2026-12-04 13:15 ET | gpu-node-1 released 11:47 ET; release notification reached the agent only at 13:15 ET (~88 min idle, not E1 work) |
| PF | PASS | 2026-12-04 13:15 | 2026-12-04 13:16 ET | live preflight P1–P6 all pass (worst synthetic prompt 3,892 tokens; long request accepted) |
| B02a | invalidated | 2026-12-04 13:16 | 2026-12-04 13:18 ET | APC phase over Wi-Fi: latencies network-contaminated (E-D11); archived; rerun from node |
| B05a | stopped | 2026-12-04 13:19 | 2026-12-04 13:25 ET | 5 runs done over Wi-Fi, then stopped: TTFT stalls traced to Mac–node network jitter (E-D11); runs archived; diagnosis and fix 13:25–13:30 |
| B02b | done | 2026-12-04 13:30 | 2026-12-04 13:32 ET | APC phase rerun on node (localhost): 100 req, 0 failed, 103 s GPU; cold 77→665 ms, warm 26→36 ms (256→3,072 tok); noapc phase after restart |
| B05 | done | 2026-12-04 13:32 | 2026-12-04 13:55 ET | 22/22 runs from node, 0 retries; analysis below |
| B06a | done | 2026-12-04 14:00 | 2026-12-04 14:19 ET | APC arms 18/18 runs from node, 0 retries; B05 real rerun 13:57–13:59 |
| B07p | done | 2026-12-04 14:19 | 2026-12-04 14:27 ET | pilot 10/10 runs, 960 req, 0 failed; main matrix frozen (E-D13) 14:28–14:30 |
| B07m | done | 2026-12-04 14:31 | 2026-12-04 15:12 ET | main 54/54 runs, 0 failed, 0 retries |
| — | idle | 2026-12-04 15:13 | 2026-12-04 15:26 ET | controlled restart (APC off) + serve_ctl fixes; server ready 15:16:47, ~10 min GPU idle from a hung launch session (E-D14) |
| B02c/B04/B06b | done | 2026-12-04 15:27 | 2026-12-04 15:44 ET | no-cache arms: B02 noapc 1/1, B04 7/7, B06 noapc 9/9; 0 failed |
| R | done | 2026-12-04 15:44 | 2026-12-04 15:58 ET | original serving restored exactly (E-D15); serve_ctl fixes |
| B08 | done | 2026-12-04 15:59 | 2026-12-04 16:06 ET | token-level analysis of 120 runs; reuse = bound below capacity; 45–60% of tokens recomputed above capacity (queue-time eviction, inferred) |
| — | idle | 2026-12-04 16:06 | 2026-12-04 17:44 ET | no E1 work (agent context reset); no GPU held, original server running |
| B09 | done | 2026-12-04 17:44 | 2026-12-04 17:49 ET | b09_stats.py; figures restricted to B07 main parts (pilot mixing fixed) + fig02/fig08b/fig10b/fig11; 6 docs; B02 no-cache section; metrics registry closed |
| B10 | done | 2026-12-04 17:50 | 2026-12-04 17:51 ET | final report, gate report: G-E1 PASS (17/17); annotated tag e1-single-gpu-pass (local) |
