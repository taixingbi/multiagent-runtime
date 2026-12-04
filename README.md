# multiagent-runtime — Platform 3: Multi-Agent Runtime

An independent, local-only research platform. Its long-term directions are:

- multi-agent runtime optimization;
- KV cache management;
- resource sharing among agents on shared accelerators;
- distributed GPU scheduling.

Platform 3 has its own experiment numbering (E1, E2, …), research questions, protocols, milestones, manifests, traces, reports and progress tracking. It is not a continuation or subproject of any other project's experiments. In particular, it has no scientific, architectural or experimental dependency on MultiAgentFailBench P16/P16.1.

## Experiments

| ID | Title | Status | Namespace |
|---|---|---|---|
| E1 | Single-GPU multi-agent resource sharing and KV cache characterization | **complete, G-E1 PASS** (2026-12-04; tag `e1-single-gpu-pass`). Summary: `docs/e1_final_report.md` | `src/e1`, `docs/e1_*`, `configs/e1_*`, `results/e1/`, `approvals/execution/e1_*` |
| E1.5 | KV cache capacity cliff investigation (RQ1–RQ4) | **in progress**: B00 done; see `docs/e1_5/progress.md` | `src/e15`, `docs/e1_5/`, `configs/e1_5/`, `results/e1_5/`, `approvals/execution/e1_5_*` |
| E2+ | — | **not authorized**; requires separate authorization | — |

The current plan is in `docs/e1_execution_plan.md`, progress in `docs/e1_progress.md`, and decisions in `docs/e1_decisions.md`. Governing documents are under `approvals/execution/`.

## Reused components

Platform 3 reuses two repositories. It never modifies them, never imports them as packages, and pins everything it reuses. Details are in `docs/e1_provenance.md`.

| Source | What is reused |
|---|---|
| [vllm-serving-wired](https://github.com/taixingbi/vllm-serving-wired) | the vLLM deployment on gpu-node-1 and its cache-telemetry client approach |
| [multiagentfailbench](https://github.com/taixingbi/multiagentfailbench) | Planner/Executor/Verifier v1 templates, output contracts and final-answer rule (vendored in `src/e1/vendor/mafb_v1/`); normalized GSM8K/HotpotQA tasks |

## Shared-hardware constraint

gpu-node-1 is shared hardware. E1 GPU work starts only when no external workload occupies the node and every preflight check passes (`scripts/preflight.py`). The current temporary occupant is described in `configs/gpu_external_occupancy.json`. That file is a resource-availability signal only; the occupant's progress is not tracked here.

## Rules

- All changes stay local. The repository has no remote and is never pushed.
- Routine in-scope E1 operations are pre-approved. E2 needs separate authorization.
- `data/` and raw traces with task text are git-ignored. Endpoint URLs come from the environment or the git-ignored `.env` and are never committed.

## Commands

| Command | What it does |
|---|---|
| `uv sync` | install dependencies |
| `uv run pytest` | run the tests (offline, mock backend) |
| `uv run python scripts/preflight.py [--live]` | GPU preflight checks P1–P6 |
| `uv run python scripts/run_block.py <manifest> [--mock] [--dry-run]` | execute a frozen manifest from `configs/e1_experiments/`, resumably |
| `uv run python scripts/run.py --name <run> --workload W2 --layout P0 [--mock]` | run one experiment condition |
| `uv run python scripts/aggregate.py` / `scripts/figures.py` | build run tables / figures from results |
| `scripts/serve_ctl.sh status` | show the vLLM service state; also supports `idle-check`, `stop`, `start apc\|noapc`, and `restore` |
# multiagent-runtime
