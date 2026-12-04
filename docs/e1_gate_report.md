# E1 Gate G-E1 Report

Evaluated: 2026-12-04 (B10), against authorization §20 (`approvals/execution/e1_single_gpu_authorization.md`). G-E1 judges experimental completeness and integrity; it does not require positive performance results or novelty.

| # | Requirement | Evidence | Result |
|---|---|---|---|
| 1 | Exactly one GPU used for inference | All requests went to gpu-node-1 (RTX 3090); preflight P3 checks the endpoint is node-1 and never gpu-node-2 (`results/e1/preflight/*.json`); every valid run executed on node-1 against localhost (E-D11, `client` field in `run_index.jsonl`) | PASS |
| 2 | Exactly one model instance serving at a time | `serve_ctl.sh` stops the running instance and waits for port 8000 to free before any start (E-D14/E-D15). Preflight P2 found one `vllm serve` process before each phase. Final check: one process, pid 1835 | PASS |
| 3 | No AWS calls | Preflight P3 scans `src/` and `scripts/` for boto3, botocore, bedrock and amazonaws: 0 hits. No AWS credentials or endpoints used | PASS |
| 4 | Successful KV cache qualification | `docs/e1_kv_cache_qualification.md`: memory accounting matches theory exactly (74,592 tokens = 3.98 GiB); APC and no-cache microbenchmarks; `docs/e1_metrics_registry.md` closed | PASS |
| 5 | Valid no-cache baseline | B04, 7 runs, and B02 no-cache, on a server restarted with APC off (mode-checked); 0 cached tokens on every counter (`docs/e1_no_cache_baseline.md`) | PASS |
| 6 | Valid native prefix-caching experiment | B05, 22 runs, node-local (`docs/e1_native_prefix_caching.md`) | PASS |
| 7 | Valid shared-prefix experiment | B06, a 4-layout × APC on/off factorial plus real tasks (`docs/e1_shared_prefix_organization.md`) | PASS |
| 8 | Concurrent workflow evaluation | B07 main parts A, C, E and F, 3 runs each (`docs/e1_concurrent_workflows.md`) | PASS |
| 9 | Cache-pressure characterization | B07 parts B and D (`docs/e1_cache_pressure.md`). Limitation: D stayed below capacity, so delay × eviction is unmeasured; B covers pressure | PASS, limitation recorded |
| 10 | Reuse and retention analysis with documented telemetry limitations | B08 (`docs/e1_cache_reuse_analysis.md`, `e1_eviction_analysis.md`, `e1_workflow_dependency_analysis.md`). Eviction is labelled inferred: the `kv_block_*` histograms are absent and the recompute counter is unusable | PASS |
| 11 | Correctness evaluation | 120 real tasks in each of 5 conditions, task-paired McNemar and bootstrap tests (`docs/e1_statistical_report.md`) | PASS |
| 12 | Reproducible experiment manifests | 8 frozen manifests with sha256 in `manifest_index.json`, checked by `run_block.py` before each run; all 122 manifest runs completed (120 in `run_index.jsonl` plus 2 microbenchmarks); one command regenerates every table and figure | PASS |
| 13 | Complete resource accounting | `docs/e1_final_report.md` §Resources: GPU time measured and discarded, idle time, requests and tokens, wall-clock | PASS |
| 14 | Passing tests | `uv run pytest -q tests`: 16 passed; `ruff check .`: clean | PASS |
| 15 | Historical repository integrity | Source repos unchanged: vllm-serving-wired clean at `17b4869`. In MAFB, HEAD is `cf1dc3d` and the reused prompt directory is clean, with all 5 vendored files sha256-identical to source; uncommitted changes elsewhere in MAFB predate E1 and are other work (`docs/e1_provenance.md`). This repo: `git fsck` clean, history kept, no remote, nothing pushed | PASS |
| 16 | Original serving configuration restored | pid 1835 runs the exact recorded command (`--dtype float16 --max-model-len 4096 --gpu-memory-utilization 0.80 --enable-prefix-caching --enable-prompt-tokens-details`); preflight `args_match: True` (15:58 ET); re-checked in B10: idle, 0 running and 0 waiting requests (`docs/e1_environment_restoration.md`) | PASS |
| 17 | Complete block-level progress and timing reports | `docs/e1_progress.md` (every block, idle gap and invalidated attempt, in ET); `results/e1/block_tracking.jsonl` (UTC and ET per run); a §17 report after each block | PASS |

Constraints, §21: no push; E2 not started; no distributed runs; vLLM source not modified; gpu-node-2 not used; no AWS; no RL; no driver, OS, network or global infrastructure changes.

## Verdict

**G-E1: PASS.** The annotated tag `e1-single-gpu-pass` is created on the B10 commit, locally only.

Recorded limitations, which do not block the gate:

- B07 D did not reach eviction.
- Eviction is inferred, not observed.
- The correctness comparison has low power (n = 120).
- Everything ran on one server and one day; the APC on/off comparisons span a restart.
