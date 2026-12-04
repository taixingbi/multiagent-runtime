# MultiAgentRuntime

A standalone, local-only research platform for multi-agent runtime optimization, KV cache management, resource sharing and distributed GPU scheduling. It reuses serving infrastructure from `vllm-serving-wired` and agent workflow components from `multiagentfailbench`. Both stay independent: this repository reads them and vendors pinned copies (see `docs/e1_provenance.md`), and it never writes to them. It has no remote and is not pushed.

Only E1 is authorized. Later experiments (E2 and beyond) need separate authorization. The current plan is `docs/e1_execution_plan.md`.

| Experiment | Namespace | Status |
|---|---|---|
| E1 — Single-GPU multi-agent resource sharing and KV cache characterization | `src/e1`, `docs/e1_*`, `results/e1/`, `approvals/execution/e1_*` | in progress |

Data under `data/` is git-ignored. Endpoint URLs come from the environment and are never committed.

## Commands

| Command | What it does |
|---|---|
| `uv sync` | install dependencies |
| `uv run pytest` | run the tests (offline, mock backend) |
| `uv run python scripts/run.py --name <run> --workload W2 --layout P0 [--mock]` | run one experiment condition |
| `scripts/serve_ctl.sh status` | show the vLLM service state; also supports `idle-check`, `stop`, `start apc\|noapc`, and `restore` |
