# MultiAgentRuntime

A research repository for the Distributed Multi-Agent Runtime program. It is separate from MultiAgentFailBench, which this repository only reads; it never writes to it.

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
