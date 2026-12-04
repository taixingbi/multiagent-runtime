# Provenance of reused components

Platform 3 (`multiagent-runtime`) reuses material from two repositories that stay independent and unchanged. It never imports them as packages, never writes to them, and pins everything it reuses.

## vllm-serving-wired (https://github.com/taixingbi/vllm-serving-wired)

Local clone `~/Documents/paper/model-serving/vllm-serving-wired`, commit `17b4869`.

| Reused | How |
|---|---|
| The running vLLM deployment on gpu-node-1 (Qwen2.5-7B-Instruct, port 8000, `--enable-prefix-caching --enable-prompt-tokens-details`) | used as is; the original command is recorded in `results/e1/state.json` and restored after E1 |
| Client approach: `usage.prompt_tokens_details.cached_tokens`, `/reset_prefix_cache` in dev mode (`test_per_tenant_cache_retry.py`, `PER_TENANT_PREFIX_CACHE_GUIDE.md`) | reimplemented in `src/e1/client.py` |

## multiagentfailbench (https://github.com/taixingbi/multiagentfailbench)

Local clone `~/Documents/paper/platform1-multiAgentFailBench/multiagentfailbench`, HEAD `cf1dc3d`. The working tree held uncommitted changes from other work, none of them in the files E1 reuses.

| Reused | How | Pin |
|---|---|---|
| Normalized GSM8K test and HotpotQA validation tasks | read by `scripts/build_manifest.py` into git-ignored `data/e1/` | source sha256 in `configs/e1_task_manifest.json` |
| v1 role templates and answer formats (`agents/prompts/{planner,executor,verifier}_v1.txt`, `answer_formats_v1.json`) | vendored unmodified in `src/e1/vendor/mafb_v1/` | last commit `6df4e38`; sha256 in `PROVENANCE.json`, checked by a test |
| v1 output contracts (`response_format` JSON schemas, prompt hashes) | generated read-only from MAFB's `_v1_family('v1')` with `python -B`; MAFB `git status` checked before and after | `contracts.json` sha256 |
| Agent logic: answer-format slot, `UPSTREAM` rendering, JSON extraction, final-answer rule | ported in `src/e1/roles.py` (about 100 lines, standard library only) | — |
| Qwen-7B chain settings (`max_tokens` 768, `server_json_schema`) | adopted from `configs/experiments/p14_qwen7b_chain.yaml` | — |

Deliberate deviations are listed in `docs/e1_workload_design.md` and decision E-D06.
