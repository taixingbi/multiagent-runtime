# multiagent-runtime — Platform 3: Multi-Agent Runtime

An independent research platform; all experiments run on one local GPU node. Its long-term directions are:

- multi-agent runtime optimization;
- KV cache management;
- resource sharing among agents on shared accelerators;
- distributed GPU scheduling.

Platform 3 has its own experiment numbering (E1, E2, …), research questions, protocols, milestones, manifests, traces, reports and progress tracking. It is not a continuation or subproject of any other project's experiments. In particular, it has no scientific, architectural or experimental dependency on MultiAgentFailBench P16/P16.1.

## Experiments

| ID | Title | Status | Main report | Namespace |
|---|---|---|---|---|
| E1 | Single-GPU multi-agent resource sharing and KV-cache characterization | **complete**, G-E1 PASS (2026-12-04; tag `e1-single-gpu-pass`) | `docs/e1_final_report.md` | `src/e1`, `docs/e1_*`, `configs/e1_*`, `results/e1/` |
| E1.5 | KV-capacity cliff, retention, admission control and observability | **complete**, G-E1.5 PASS (2026-12-05) | `docs/e1_5/final_report.md` | `src/e15`, `docs/e1_5/`, `configs/e1_5/`, `results/e1_5/` |
| E1.5s | Token-budget generalization across workload shapes (formerly named "E1.6") | **closed at G-E1.5s-P1** (2026-12-07). P1 complete; **P2 deferred by the research owner** (not completed, not failed) | `docs/e1_5s/final_report.md` | `src/e15s`, `docs/e1_5s/`, `configs/e1_5s/`, `results/e1_5s/` |
| E1.6 | Single-GPU, single-session multi-agent workflow topology characterization | **complete** (2026-12-07, T16-D14) | `docs/e1_6/final_report.md` | `src/e16`, `docs/e1_6/`, `configs/e1_6/`, `results/e1_6/` |
| E1.7-Prefix | Topology-aware shared prefix scheduling pilot | **closed, NO-GO** (2026-12-07; accepted by owner 2026-12-08) | `docs/e1_7_prefix_pilot_report.md` | `docs/e1_7_prefix_*`, `results/e1_7p/` |
| E1.8-Context | Cache-aware context management pilot | **closed, NO-GO for compression**; A2 adopted as context baseline (2026-12-07; accepted 2026-12-08) | `docs/e1_8_context_pilot_report.md` | `src/e18c`, `docs/e1_8_context_*`, `results/e1_8c/` |
| E2 | Multi-GPU (two replicas), single-session multi-agent placement | **Baseline complete, stopped at the E2 baseline gate** (2026-12-08): 672 workflows; co-location wins except in prefill-heavy map-reduce (0.78–0.86); formal gate GO, selector capture 88.4% (see `docs/e2_baseline_report.md`); node-2 restored | `docs/e2_experimental_protocol.md` | `docs/e2_*`, `scripts/e2_*`, `results/e2/` |

Naming note: the name "E1.6" was reused. Decision IDs `E16-Dxx` and commits prefixed `E1.6:` before a79385a belong to E1.5s. The topology study uses `T16-Dxx` and the commit prefix `E1.6 (topology):`. See `docs/e1_5s/naming.md`.

## Research review and planning (2026-12-07, CPU only)

| Document | Content |
|---|---|
| `docs/research_summary.md` | Each experiment's questions, configuration, verdicts, findings, negative results and limitations; confirmatory vs exploratory vs pilot |
| `docs/e1_6_deep_analysis.md` | E1.6 in depth: Amdahl fit of fan-out, loop context growth, hybrid composition, pilot vs confirmatory |
| `docs/cross_experiment_findings.md` | How the findings relate: complementary, conditional or in tension |
| `docs/research_gap_analysis.md` | Candidate directions A–E against evidence, literature, cost and novelty |
| `docs/next_stage_recommendation.md` | Ranked recommendation for the next phase (awaiting the owner's decision) |
| `docs/paper_roadmap.md` | Two paper lines, missing experiments, baselines, threats and venues |

Post-hoc tables for the review are in `results/review/` (`scripts/review_e16_extras.py`, `scripts/review_cross.py`). They are exploratory and change no experiment's verdict.

## Reused components

Platform 3 reuses two repositories. It never modifies them, never imports them as packages, and pins everything it reuses. Details are in `docs/e1_provenance.md`.

| Source | What is reused |
|---|---|
| [vllm-serving-wired](https://github.com/taixingbi/vllm-serving-wired) | the vLLM deployment on gpu-node-1 and its cache-telemetry client approach |
| [multiagentfailbench](https://github.com/taixingbi/multiagentfailbench) | Planner/Executor/Verifier v1 templates, output contracts and final-answer rule (vendored in `src/e1/vendor/mafb_v1/`); normalized GSM8K/HotpotQA tasks |

## Shared-hardware constraint

gpu-node-1 is shared hardware. GPU work starts only when no external workload occupies the node and every preflight check passes (`scripts/preflight.py`). The current temporary occupant is described in `configs/gpu_external_occupancy.json`. That file is a resource-availability signal only; the occupant's progress is not tracked here.

## Rules

- Work is committed locally. The repository has a GitHub remote (`origin`); it is pushed only when the owner explicitly asks (last push: `013f4cc`, 2026-12-07).
- Each phase runs only within its written approval. E2 GPU work and any new phase need separate authorization. No AWS or Bedrock calls.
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
