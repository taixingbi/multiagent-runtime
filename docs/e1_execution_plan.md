# E1 Execution Plan (revision 2, 2026-12-04 11:04 ET)

Governing documents: `approvals/execution/e1_single_gpu_authorization.md` (scope, blocks B01–B10, gate G-E1) and `approvals/execution/e1_plan_update_2026-12-04_repository.md` (repository and scheduling update). **The scientific scope, blocks and gate are unchanged.** Revision 2 changes only where the work lives and when GPU blocks may start.

## What changed in revision 2

| Item | Revision 1 | Revision 2 |
|---|---|---|
| Repository | `~/Documents/paper/multiagent-runtime` (local) | Standalone local repo `~/Documents/paper/platform3-multiagent-runtime/multiagent-runtime`, history preserved, **no remote**, never pushed |
| Program scope of the repo | E1 workspace | Long-term platform for multi-agent runtime optimization, KV cache management, resource sharing and distributed GPU scheduling. Later experiments (E2+) get their own namespaces and require separate authorization |
| Source repositories | read-only references | Unchanged: independent, read-only, never imported as packages, never written to. Reused material is vendored with commit hash and sha256 (see `docs/e1_provenance.md`) |
| Agent roles | E1-specific role text | Planner/Executor/Verifier reuse MultiAgentFailBench frozen `v1` role templates and output contracts (E-D05) |
| GPU start condition | after P16.1 releases node-1 | after P16.1 releases node-1 **and** `scripts/preflight.py` passes every check |

## Source pins (recorded 2026-12-04 11:03 ET)

| Source | Local clone | Commit | Use |
|---|---|---|---|
| vllm-serving-wired | `~/Documents/paper/model-serving/vllm-serving-wired` | `17b4869` | serving deployment on gpu-node-1, `cached_tokens` client approach, `/reset_prefix_cache` |
| multiagentfailbench | `~/Documents/paper/platform1-multiAgentFailBench/multiagentfailbench` | `cf1dc3d` (working tree has uncommitted P16.1 changes outside the vendored files) | normalized GSM8K/HotpotQA tasks; v1 role templates and output contracts |

## Block schedule

| Block | Resource | Status | Gate to start |
|---|---|---|---|
| B01 literature and environment audit | CPU | done 10:36 ET | — |
| B03 workload implementation | CPU | done 10:44 ET; revised by CPU prep (MAFB role reuse) | — |
| CPU prep (C1–C3) | CPU | in progress | — |
| B02 GPU memory and cache qualification | GPU | waiting | P16.1 released + preflight PASS |
| B04 no-cache baseline | GPU | waiting | B02 PASS |
| B05 native prefix caching | GPU | waiting | B04 done |
| B06 shared-prefix organization | GPU | waiting | B05 done |
| B07 concurrency and cache pressure | GPU | waiting | B06 done |
| B08 reuse and eviction analysis | CPU (sim done offline) / GPU traces | partial (simulator) | B07 traces |
| B09 statistics and bottlenecks | CPU | scripts prepared offline | B08 |
| B10 report and gate G-E1 | CPU | — | B09 |

## CPU preparation while P16.1 runs

| ID | Work |
|---|---|
| C1 | Reuse MultiAgentFailBench v1 Planner/Executor/Verifier templates and output parsing inside layouts P0–P3 |
| C2 | Missing tooling: `scripts/tokenize_manifest.py`, `scripts/preflight.py`, frozen per-block experiment manifests for B02/B04–B07 with checksums, end-to-end mock dry runs |
| C3 | B09 analysis tooling (bootstrap CIs, paired tests, figures) exercised on mock traces; metrics registry draft; lint clean |

## Preflight (all must pass before any GPU request)

1. No P16.1 / MultiAgentFailBench process active locally; `vllm:num_requests_running` and `_waiting` are 0 on node-1 for 3 consecutive samples 20 s apart.
2. Serving process matches the recorded original command (`results/e1/state.json`), model Qwen2.5-7B-Instruct, vLLM 0.17.1.
3. Only gpu-node-1 configured; no AWS credentials or Bedrock endpoints referenced by the E1 runner.
4. Manifests frozen and their sha256 match `configs/e1_experiments/manifest_index.json`.
5. Tests pass; repo clean; disk space on node-1 and locally > 5 GiB.

## Not authorized

E2, distributed experiments, gpu-node-2, AWS, vLLM source changes, new model downloads, RL training, pushing to GitHub.
