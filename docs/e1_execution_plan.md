# E1 Execution Plan (revision 3, 2026-12-04 11:27 ET)

**Status: complete. All blocks B01–B10 are done and G-E1 passed (2026-12-04 17:51 ET; `docs/e1_gate_report.md`). E2 is not started.**

**Platform 3 (Multi-Agent Runtime), experiment E1.** Platform 3 is an independent research platform with its own experiment numbering, protocols, milestones, manifests, traces, reports and progress tracking. E1 is its first experiment. It is not part of any other project's experiment series.

Governing documents (`approvals/execution/`):

| Document | Role |
|---|---|
| `e1_single_gpu_authorization.md` | scientific scope, blocks B01–B10, gate G-E1 (unchanged) |
| `e1_plan_update_2026-12-04_repository.md` | standalone repository; reuse of the two source repositories |
| `platform3_independence_2026-12-04.md` | Platform 3 independence; external workloads are resource constraints only |

**Unchanged across revisions:** the scientific scope, blocks B01–B10, gate G-E1, the frozen manifests (`configs/e1_experiments/manifest_index.json`), the completed CPU preparation and its validation results.

## Revision history

| Rev | Date (ET) | Change |
|---|---|---|
| 1 | 2026-12-04 10:25 | initial plan from the authorization |
| 2 | 2026-12-04 11:04 | standalone local repository; MultiAgentFailBench v1 roles reused (E-D05); preflight gate added |
| 3 | 2026-12-04 11:27 | Platform 3 independence made explicit; external GPU occupancy moved to a resource-only config (`configs/gpu_external_occupancy.json`, E-D09); no change to science, manifests or results |

## Source pins (recorded 2026-12-04 11:03 ET)

| Source | Local clone | Commit | Use |
|---|---|---|---|
| vllm-serving-wired | `~/Documents/paper/model-serving/vllm-serving-wired` | `17b4869` | serving deployment on gpu-node-1, `cached_tokens` client approach, `/reset_prefix_cache` |
| multiagentfailbench | `~/Documents/paper/platform1-multiAgentFailBench/multiagentfailbench` | `cf1dc3d` (vendored prompt files last changed in `6df4e38`; the working tree's uncommitted changes touch none of them) | normalized GSM8K/HotpotQA tasks; v1 role templates and output contracts |

Both repositories are read-only for Platform 3 and stay unchanged.

## Block schedule and status

| Block | Resource | Status | Gate to start |
|---|---|---|---|
| B01 literature and environment audit | CPU | done (10:25–10:36) | — |
| B03 workload implementation | CPU | done (10:37–10:44); revised in C1 | — |
| CPU preparation C1–C3 | CPU | done (11:05–11:18) | — |
| B02 GPU memory and cache qualification | GPU | waiting for node availability | gpu-node-1 released + preflight PASS |
| B05 native prefix caching | GPU | waiting | B02 PASS |
| B06 shared-prefix organization (APC on) | GPU | waiting | B05 done |
| B07 concurrency and cache pressure (pilot, then frozen main) | GPU | waiting | B06 done |
| B04 no-cache baseline (+ B02/B06 no-cache arms) | GPU | waiting | one controlled restart with APC off |
| restore original serving command | GPU node | — | after the last no-cache arm |
| B08 reuse and eviction analysis | CPU | simulator ready | B07 traces |
| B09 statistics and bottlenecks | CPU | tooling ready (mock-validated) | B08 |
| B10 report and gate G-E1 | CPU | — | B09 |

Execution order on the GPU follows `manifest_index.json`: `B02_apc → B05 → B06_apc → B07_pilot → (restart, APC off) → B02_noapc → B04 → B06_noapc → restore`. This needs two restarts in total. Block IDs keep the authorization's numbering; only their execution order differs.

## Completed CPU preparation (not to be repeated)

| ID | Result | Validation |
|---|---|---|
| C1 | MultiAgentFailBench v1 Planner/Executor/Verifier reused (vendored, sha256-pinned); P0 = MAFB-native layout | provenance and parity tests |
| C2 | 7 frozen manifests (68 runs, ~4.8k requests), resumable `run_block.py`, `preflight.py` P1–P6, sampling pins | all 68 runs executed on the mock backend; P2–P5 pass live |
| C3 | `aggregate.py`, `stats.py`, `figures.py` (10 of 14 figures), 1 s metrics poller, metrics registry draft | 15 tests; mock aggregation and figures |

## Preflight (every check must pass before any GPU request)

1. **P1 node released.** Every external occupant listed in `configs/gpu_external_occupancy.json` is released, and node-1 shows 0 running and 0 waiting requests in 3 samples 20 s apart.
2. **P2 serving.** The process matches the recorded original command (or the E1 no-cache restart); vLLM 0.17.1; Qwen2.5-7B-Instruct; dev mode; prefix-caching mode as the manifest requires.
3. **P3 scope.** The endpoint is gpu-node-1 (never gpu-node-2), and the code contains no AWS or Bedrock calls.
4. **P4 manifests.** sha256 values match the frozen index, and regeneration is byte-identical.
5. **P5 repository.** Tests pass, the tree is clean, and both machines have more than 5 GiB free.
6. **P6 lengths (live).** Worst-case prompts fit the 4,096-token context, and one long request is accepted.

## External resource constraint

gpu-node-1 is shared hardware. When E1's CPU work was done, another project's workload (listed in `configs/gpu_external_occupancy.json`) was using the node. That is a **temporary resource-occupancy constraint only**. E1 has no scientific, architectural or experimental dependency on it, does not track its progress, and does not interrupt it (authorization §4). GPU blocks start automatically once P1–P6 pass.

## Reporting

After every block: status, actual ET start and end, duration, GPU busy and idle time, requests (failed), tokens, cache hit rate, GPU utilization, findings, problems, and the next block with a revised ETA. Long blocks get a report about every 10 minutes. Then work continues automatically.

## Not authorized

E2 and later experiments, distributed experiments, gpu-node-2, AWS, vLLM source changes, new model downloads, RL training, pushing to GitHub.
