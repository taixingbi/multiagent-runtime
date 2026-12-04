# E1 — Multi-Agent Workload Design (B03)

Status: implemented and tested offline (mock backend), 2026-12-04 ET; revised in C1 to reuse MultiAgentFailBench v1 agents. No GPU was used.

## Agents and endpoint

Revised 2026-12-04 11:07 ET (C1, decisions E-D05 and E-D06). No GPU data existed before this revision.

Planner, Executor and Verifier are three **logical** agents sharing **one** vLLM endpoint and one model instance (Qwen2.5-7B-Instruct on gpu-node-1). They reuse MultiAgentFailBench's frozen `v1` agents:

- role templates `planner_v1`, `executor_v1`, `verifier_v1` and the per-domain answer formats, vendored unmodified with sha256 pins (`src/e1/vendor/mafb_v1/PROVENANCE.json`, checked by a test);
- JSON output contracts (plan / candidate / verdict) and the server-side `response_format` schemas, generated from MAFB's own code;
- MAFB's upstream rendering (`UPSTREAM <TYPE> FROM <ROLE>:` + canonical JSON), JSON extraction, and final-answer rule (accept → candidate, revise → verifier answer, reject → no answer).

The port lives in `src/e1/roles.py`. E1 does not import MultiAgentFailBench.

Deviations from MAFB, all deliberate:

| Item | MAFB | E1 | Why |
|---|---|---|---|
| Verifier input | candidate only | plan + candidate (E-D06) | P3's append-only transcript necessarily contains the plan; every layout must carry the same information |
| Unparsable upstream output | workflow stops (`invalid_output`) | passed on verbatim; scored as invalid | keeps the request sequence identical across cache conditions |
| Synthetic `doc` domain | not present | uses the `qa` answer format | performance-only tasks |
| Sampling | T=0.7, top_p 0.8 | T=0 (W6 executors 0.7, distinct seeds) | deterministic outputs make cached and uncached runs comparable |

Agents never see references. Only `src/e1/evaluate.py` reads `data/e1/references.jsonl`, and a test enforces this.

Generation settings:

| Setting | Value |
|---|---|
| Temperature | 0 (W6 executors: 0.7 with distinct seeds) |
| `max_tokens` | 768 for every role (MAFB `p14_qwen7b_chain`) |
| `response_format` | MAFB per-role JSON schema on real-task runs (MAFB `output_policy: server_json_schema`) |
| Fixed-length mode (`--fixed-output N`) | `ignore_eos` + `min_tokens` = N, used for synthetic performance runs; `response_format` off, because grammar-constrained termination conflicts with `ignore_eos` |

## Prompt layouts

Source: `src/e1/prompts.py`. The exact text, schemas and visibility rules are persisted in `configs/e1_prompt_templates.json` (registry sha256 `b5afe542…`). Every layout delivers the same information to each role; only order and message structure change (unit-tested).

| Layout | System message | User message(s) | Expected token-identical prefix across roles |
|---|---|---|---|
| P0 original (MAFB-native) | role template | `TASK:` + question, then context, then `UPSTREAM` blocks | only the chat-template opener (< 1 block) |
| P1 shared-first | COMMON | `TASK:` context first, then question; **then** role template + `UPSTREAM` blocks | system + task context |
| P2 explicit sections | COMMON | `## Shared context` / `## Shared workflow state` (`UPSTREAM` blocks) / `## Agent-private instructions` (role template) | P1's prefix, plus the plan for executor→verifier |
| P3 workflow-aware | COMMON | append-only transcript: each agent's raw output becomes an assistant turn and the next role template a new user turn | each request extends the previous one, including the previous agent's output |

P0 is MultiAgentFailBench's own `AgentSpec.build_context` (unit-tested), satisfying "retain the existing role-specific prompt layout". P1–P3 move the role template from the system message into the user turn. That is an instruction-hierarchy change, so B06 measures its semantic effect (adherence, JSON validity, verifier effect, correctness) rather than assuming equivalence. COMMON says the role instructions take precedence.

P3 is the only layout in which a request can reuse KV blocks created while decoding the previous agent's output. Two things can break that reuse, and B05 and B06 measure both at token level:

- re-tokenizing the output text may not reproduce the generated token ids;
- the template inserts `<|im_end|>` after the output.

## Workloads

| ID | Definition | Implementation |
|---|---|---|
| W1 | single-agent control: one Executor-style request, no plan | `run_w1` |
| W2 | sequential Planner → Executor → Verifier | `run_w2` (optional dependency gap `--gap`) |
| W3 | K agents on one common context, issued concurrently, no upstream outputs | `run_w3` |
| W4 | N concurrent W2 workflows over distinct tasks (closed loop) | `run_concurrent(..., "W4")` |
| W5 | N concurrent W2 workflows over synthetic tasks whose first ⌊f·4⌉ of 4 documents come from a common pool, in the same order | `synthetic_w5`, `run_concurrent(..., "W5")` |
| W6 | fork/join: Planner → k parallel Executors → Verifier over all candidates (optional) | `run_w6` |

**Driver.** A closed loop with N workflow slots; each slot takes the next task when its workflow ends.

**Dependency interval.** `--gap s` sleeps between dependent steps, simulating tool or think time. This is the lever for the reuse-distance experiments in B07.

## Task sets

| Set | Source | Use |
|---|---|---|
| Real math | 60 GSM8K test tasks | correctness |
| Real QA | 60 HotpotQA validation tasks with their 10 supplied paragraphs as documents (median 4.8k characters, about 1.2k tokens, max 5.9k characters) | document-grounded correctness |
| Synthetic | deterministic pseudo-text documents of a controlled word count | performance only; their answers are never scored |

The real tasks come from MultiAgentFailBench normalized data and were read without modification, using seed 20261204. Their manifest is `configs/e1_task_manifest.json`, which holds ids, source sha256 and dataset revisions; the task text itself is git-ignored. **Synthetic performance results are never reported as task effectiveness.**

## Trace schema

Each run writes `results/e1/raw/<run>/request_ledger.jsonl`, one row per request:

| Field group | Fields |
|---|---|
| Identity | `request_id`, `workflow_id`, `workload`, `task_id`, `agent_id`, `role` |
| Dependencies | `order`, `parent_request_id`, `depends_on` |
| Condition | `condition`, `layout`, `concurrency`, `shared_fraction`, `gap_s`, `synthetic` |
| Tokens | `input_tokens`, `output_tokens`, `cached_tokens` (server-reported `prompt_tokens_details.cached_tokens`) |
| Timing | `t_start`, `t_first`, `t_end` (epoch s), `ttft_ms` (first streamed content), `e2e_ms` |
| Status | `status`, `finish_reason`, `error`, `temperature`, `max_tokens` |

`request_manifest.jsonl` holds the exact messages and output text for each `request_id`.

Token ids, the shared- and private-context token counts and the actual token-level longest common prefix (LCP) are added **post-hoc** with `/tokenize`, so tokenization does not perturb timing.

Queue time is not exposed per request. Server-side queue, prefill and decode time come from histogram deltas (`metrics_delta.json`). GPU utilization, memory and power come from `gpu.csv`, sampled every 500 ms.

Each run also records `meta.json`:

- the server's `cache_config_info` as read back from the server;
- the template hash;
- task ids;
- ET start and end times.

## Tests

`tests/test_e1.py` covers:

- information equivalence of the layouts;
- P3 append-only;
- P0 < P1 LCP;
- hash chaining and full-block-only caching;
- LRU tail-first eviction;
- OPT ≥ LRU;
- evaluator, MAFB final-answer rule and role adherence;
- P0 = MAFB `build_context`;
- vendored-file sha256 provenance;
- `response_format` only on real-task runs;
- W6 candidates rendered as separate blocks;
- the trace schema across W2, W3, W4 and W6;
- the W5 shared prefix;
- reference isolation.

## Scripts

| Script | Purpose |
|---|---|
| `scripts/microbench.py` | B02 |
| `scripts/run.py` | one condition |
| `scripts/serve_ctl.sh` | controlled restart and restore. Refuses while requests are running or waiting, or while a MultiAgentFailBench job is active. Never overwrites the original log. |
| `scripts/build_manifest.py` | builds the real-task manifest |
