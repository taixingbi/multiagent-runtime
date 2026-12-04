# MultiAgentRuntime — E1: Single-GPU Multi-Agent Resource Sharing and KV Cache Characterization

## 1. Execution Authorization

Execute a new systems research experiment investigating resource sharing among multiple logical LLM agents running on one physical GPU and one model instance.

This is the first foundational experiment of a potential Distributed Multi-Agent Runtime research program.

The objective is experimental characterization and bottleneck discovery, not claiming that ordinary prefix caching is a novel contribution.

### Existing repositories

Serving infrastructure:

https://github.com/taixingbi/vllm-serving-wired

Multi-agent workflow reference:

https://github.com/taixingbi/multiagentfailbench

Use the existing serving repository as the primary infrastructure reference.

Reuse compatible Planner, Executor and Verifier implementations from MultiAgentFailBench.

Keep the experiment in an isolated namespace or research directory.

Do not modify frozen MultiAgentFailBench research artifacts.

Do not automatically create a new GitHub repository.

Save this complete authorization verbatim under the selected research workspace:

`approvals/execution/e1_single_gpu_authorization.md`

Verify the END OF AUTHORIZATION marker before beginning.

## 2. Autonomous Execution

All routine operations within this authorization are pre-approved.

- Execute B01–B10 continuously.
- Automatically proceed after every completed block.
- Do not request routine intermediate approval.
- Do not request repeated reservation confirmation for gpu-node-1 when preflight is clean.
- Automatically resolve ordinary implementation errors.
- Retry transient failures within bounded limits.
- Resume interrupted jobs from persisted checkpoints.
- Continue unaffected experiments when optional measurements are unavailable.
- Do not terminate the study because results are negative or expected improvements do not appear.

Only request intervention for a major unrecoverable blocker, unauthorized infrastructure changes, security problems or scientific integrity failures.

Respect existing tool permission boundaries.

Never disable security controls globally.

Always report progress, actual time consumption, resource consumption and findings after every block.

Continue automatically after reporting.

## 3. Research Scope

### In scope

- One physical GPU.
- One model instance.
- One vLLM serving instance at a time.
- Multiple logical agents.
- Shared model weights.
- Native automatic prefix caching.
- KV Cache reuse.
- GPU memory pressure.
- Concurrent agent workflows.
- Cache competition.
- Cache eviction and recomputation.
- Workflow-aware prompt organization.
- Agent dependency and cache reuse patterns.

### Out of scope

- Cross-GPU KV Cache transfer.
- Distributed GPU scheduling.
- AWS Bedrock.
- Multi-node inference.
- Tensor parallelism.
- RL training.
- Custom KV Cache replacement algorithms.
- vLLM source-code modifications.
- New model downloads.

Do not expand into these directions during E1.

They may become separate research phases after E1.

## 4. Authorized Resources

Primary GPU:

`gpu-node-1`

Hardware:

- NVIDIA RTX 3090.
- 24 GB VRAM.

Expected existing model:

`Qwen2.5-7B-Instruct`

Expected serving engine:

vLLM.

Inspect the actual running configuration rather than assuming historical settings are unchanged.

Use the existing model weights.

Do not use gpu-node-2.

Do not use AWS.

Do not interrupt unrelated experiments.

Record the original serving configuration before making any reversible experimental configuration changes.

Controlled experimental restarts of the dedicated vLLM service, including enabling or disabling prefix caching, are authorized only when the node is not serving unrelated workloads.

Do not change drivers, operating-system settings, network configuration or global infrastructure.

Restore the original serving configuration after E1.

## 5. Scientific Motivation

Multiple agents often process overlapping information:

- System instructions.
- Task descriptions.
- Source documents.
- Retrieved context.
- Tool results.
- Conversation history.
- Intermediate workflow state.

When these agents use the same model instance, they may reuse compatible cached attention computations.

However, different role instructions, execution order, concurrent workloads and finite GPU memory can reduce the effectiveness of caching.

E1 should establish:

1. How much computation is actually shared?
2. Which workflow structures enable or prevent reuse?
3. How does concurrency affect cache availability?
4. Under what conditions is recomputation necessary?
5. Which performance bottlenecks remain after enabling prefix caching?
6. Does workflow structure contain useful information for future cache scheduling?

Do not treat the observation that cached prefill is faster as a new scientific contribution.

Focus on identifying measurable limitations and future scheduling opportunities.

## 6. Execution Plan

| Block | Objective | Resource | Initial ETA |
|---|---|---|---|
| B01 | Literature and environment audit | CPU | 15–30 min |
| B02 | GPU memory and cache qualification | GPU | 15–30 min |
| B03 | Multi-agent workload implementation | CPU | 20–40 min |
| B04 | No-cache baseline | GPU | 20–40 min |
| B05 | Native prefix caching | GPU | 20–40 min |
| B06 | Shared-prefix prompt organization | GPU | 20–40 min |
| B07 | Concurrent workflows and cache pressure | GPU | 40–80 min |
| B08 | Reuse and eviction analysis | CPU/GPU | 30–60 min |
| B09 | Statistics and bottleneck analysis | CPU | 20–40 min |
| B10 | Research report and final gate | CPU | 20–30 min |

Revise ETAs after the initial pilot.

Use finite experiment manifests, bounded concurrency and bounded request timeouts.

Do not increase workload indefinitely.

## 7. B01 — Literature Review and Environment Audit

Conduct a focused literature review covering:

- PagedAttention.
- vLLM Automatic Prefix Caching.
- RadixAttention and SGLang.
- KV Cache memory management.
- Cache-aware LLM scheduling.
- Multi-agent LLM serving.
- Workflow-aware inference scheduling.
- Cache eviction.
- Multi-tenant cache competition.
- Distributed inference systems.

Investigate relevant work such as Mooncake, LMCache, RelayCaching, TokenDance and CacheScout if their original publications or repositories can be verified.

Do not assume previous summaries of these papers are accurate.

Read original sources and verify publication details.

Separate existing engineering mechanisms from potential research gaps.

### Environment inspection

Record:

- GPU model.
- GPU memory.
- Driver version.
- CUDA version.
- vLLM version.
- Model revision.
- Model architecture.
- Tokenizer revision.
- Weight precision.
- KV Cache precision.
- GPU memory utilization setting.
- Maximum context length.
- Maximum concurrent sequences.
- Cache block size.
- Prefix caching configuration.
- Chunked prefill configuration.
- Available metrics.
- Existing workloads.
- Serving endpoint configuration.

Review the existing vllm-serving-wired repository before implementing new infrastructure.

Deliverables:

- `docs/e1_literature_review.md`
- `docs/e1_environment_audit.md`
- `docs/e1_research_gap_matrix.md`

## 8. B02 — GPU Memory and KV Cache Qualification

Establish exactly how KV Cache behaves in the existing serving environment.

### GPU memory accounting

Distinguish:

- Model weight memory.
- Allocated KV Cache memory pool.
- Occupied KV Cache blocks.
- Reusable cached blocks.
- Runtime activation and workspace memory.
- Total GPU memory reported by NVIDIA tools.

Do not assume total GPU memory allocation equals active KV Cache occupancy.

vLLM may preallocate cache memory.

Therefore, GPU memory reported by nvidia-smi alone is insufficient for measuring cache utilization.

### KV Cache size

Calculate theoretical KV Cache memory per token using the actual model configuration:

KV bytes per token = 2 × number of layers × number of KV heads × head dimension × bytes per cache element.

Compare theoretical estimates against observable serving-engine allocation.

Account for cache block rounding and implementation overhead where applicable.

### Metrics qualification

Inspect the actual vLLM metrics endpoint and supported telemetry.

Identify available measurements for:

- Prefix-cache queries.
- Prefix-cache hits.
- Cached token counts.
- KV Cache utilization.
- Running requests.
- Waiting requests.
- Request latency.
- TTFT.
- Prefill time.
- Decode time.
- Preemption.
- Recomputed tokens.
- Cache eviction or block reuse.

Metric names may differ by vLLM version.

Do not invent unsupported metrics.

If exact eviction events or block-level ownership are unavailable, report the limitation and use explicitly labeled indirect measurements.

### Microbenchmark

Measure identical requests under:

1. Prefix caching disabled.
2. Prefix caching enabled, cold cache.
3. Prefix caching enabled, warm matching prefix.
4. Prefix caching enabled, nonmatching prefix.

Suggested input lengths:

- 256 tokens.
- 512 tokens.
- 1,024 tokens.
- 2,048 tokens.
- 3,072 tokens.
- Larger lengths only if supported by the existing context limit.

Keep input plus output within the configured context window.

Use controlled output lengths.

Measure TTFT, end-to-end latency, input tokens, cached tokens and output throughput.

Verify that cache reuse actually occurs before starting multi-agent experiments.

Deliverables:

- `docs/e1_kv_cache_qualification.md`
- `docs/e1_metrics_registry.md`
- Reproducible microbenchmark.
- GPU memory and cache allocation tables.

## 9. B03 — Multi-Agent Workload Implementation

Implement three logical agents:

- Planner.
- Executor.
- Verifier.

All three must use the same vLLM endpoint and model instance.

### Workflow

Task → Planner → Executor → Verifier → Final answer.

Each agent has its own role instruction and private input state.

All agents may share common task information.

Example common context:

- Task description.
- Source documents.
- Reference information available to the runtime.
- Shared workflow instructions.

Example agent-private context:

- Planner instructions.
- Executor instructions.
- Verifier instructions.
- Intermediate outputs.
- Role-specific constraints.

Do not give agents access to hidden evaluation answers.

Preserve logical agent boundaries even though they share the physical model instance.

### Workload classes

W1: Single-agent inference control.

W2: Sequential Planner–Executor–Verifier workflow.

W3: Multiple independent agents consuming the same common context.

W4: Multiple concurrent workflows with distinct task contexts.

W5: Multiple concurrent workflows with partially shared documents.

W6: Fork/join workflow with parallel independent candidates followed by verification.

Keep W6 optional if implementation scope becomes excessive.

### Task domains

Use compatible existing datasets where available:

- Mathematics.
- Question answering.
- Document-grounded reasoning.

Prefer workloads with controllable shared-context lengths.

Use synthetic documents for performance microbenchmarks and real benchmark tasks for correctness measurements.

Do not confuse synthetic workload performance with real-task effectiveness.

### Required trace fields

Record:

- Workflow ID.
- Agent ID.
- Agent role.
- Parent request ID.
- Request order.
- Dependency information.
- Shared-context token count.
- Private-context token count.
- Actual tokenized prefix length.
- Input/output tokens.
- Cached tokens where available.
- Start and end timestamps.
- TTFT.
- End-to-end latency.
- Queueing time where available.
- Request status.
- Output correctness where applicable.

Persist task manifests and exact prompt templates.

Deliverables:

- `docs/e1_workload_design.md`
- Multi-agent workload runner.
- Prompt templates.
- Trace schema.
- Unit and integration tests.

## 10. B04 — No-Cache Baseline

Disable automatic prefix caching using the supported configuration for the installed vLLM version.

Keep every other serving configuration identical where possible.

Run the sequential multi-agent workflows.

Each request must independently compute its input prefix.

Important:

Disabling automatic prefix caching does not disable the ordinary per-request KV Cache used during autoregressive decoding.

This baseline disables cross-request prefix reuse, not normal model decoding.

### Measurements

Record:

- TTFT by agent role.
- End-to-end workflow latency.
- Prefill latency.
- Decode latency.
- Input and output tokens.
- GPU utilization.
- GPU memory allocation.
- Active KV Cache occupancy where observable.
- Request throughput.
- Workflow throughput.
- Correctness.

Use the same task manifest and comparable generation settings across subsequent experiments.

Repeat configurations sufficiently to estimate measurement variability.

Deliverables:

- `docs/e1_no_cache_baseline.md`
- Raw traces.
- Baseline latency and throughput tables.

## 11. B05 — Native Prefix Caching

Enable native vLLM automatic prefix caching.

Use the original multi-agent prompt templates without deliberately optimizing their prefix structure.

Measure how much natural prefix reuse occurs.

### Comparisons

Compare against B04 under identical:

- Tasks.
- Model weights.
- Sampling configuration.
- Output-length controls.
- Workload arrival patterns.
- Resource limits.

Evaluate both cold-cache and warm-cache conditions.

Do not mix cold and warm measurements.

Avoid accidental reuse across experimental conditions.

Use supported cache-reset mechanisms or isolated service restarts where necessary.

### Important questions

- Do Planner, Executor and Verifier actually share a token-identical prefix?
- How much of the input is reused?
- Does placing different role instructions near the beginning prevent reuse of later common content?
- Does the request's chat template introduce additional differences?
- Does native caching improve TTFT but not total workflow latency?
- Does reuse increase as shared-context length increases?

Measure the longest common prefix at the actual token level.

Do not estimate cache reuse solely from shared text length.

Deliverables:

- `docs/e1_native_prefix_caching.md`
- Prefix reuse tables.
- Cold/warm performance comparisons.

## 12. B06 — Shared-Prefix Prompt Organization

Investigate whether reorganizing common and private information increases native prefix reuse.

### Configuration P0: Original prompt

Retain the existing role-specific prompt layout.

### Configuration P1: Shared context first

Use a common, semantically appropriate instruction structure followed by shared task context.

Place compatible role-specific instructions and private information after the common prefix.

Do not weaken instruction hierarchy or agent requirements solely to increase cache reuse.

### Configuration P2: Shared context plus private suffix

Explicitly separate:

- Common instructions.
- Shared documents.
- Shared task state.
- Agent-private instructions.
- Agent-private inputs.

### Configuration P3: Workflow-aware context organization

Where semantically valid, organize intermediate workflow information to preserve reusable prefixes across dependent requests.

This is prompt organization using native caching, not a custom cache algorithm.

### Factorial control

Where feasible compare:

- Original prompt, caching disabled.
- Original prompt, caching enabled.
- Reorganized prompt, caching disabled.
- Reorganized prompt, caching enabled.

This separates the effects of prompt changes from the effects of caching.

### Semantic validation

Prompt reorganization may change model behavior.

Measure:

- Final-answer correctness.
- Instruction adherence.
- Agent-role adherence.
- Output formatting.
- Verification behavior.
- Harmful changes to correct answers where applicable.

Do not claim semantically equivalent behavior without evidence.

Preserve all prompts and exact token sequences.

### Measurements

- Actual common-prefix length.
- Cache hit rate.
- Cached-token fraction.
- TTFT.
- Workflow latency.
- Accuracy.
- Additional prompt overhead.

Deliverables:

- `docs/e1_shared_prefix_organization.md`
- Prompt-layout comparison tables.
- Correctness and instruction-adherence report.

## 13. B07 — Concurrent Workflows and KV Cache Pressure

This is the main systems characterization experiment.

Investigate how shared KV Cache behaves when multiple agent workflows compete for one GPU.

### Concurrency levels

Initial candidate levels:

1, 2, 4, 8 and 16 concurrent workflows.

Adjust the upper limit based on preflight and observed memory pressure.

Do not intentionally trigger uncontrolled OOM conditions.

### Workload patterns

Evaluate:

- Sequential steady arrivals.
- Controlled concurrent arrivals.
- Bursty arrivals.
- Short-context workflows.
- Long-context workflows.
- Mixed short and long workflows.
- Workflows sharing a common document.
- Workflows with entirely distinct documents.

### Shared-context fractions

Where context limits permit, construct workloads with approximate common-prefix fractions of:

- 0%.
- 25%.
- 50%.
- 75%.
- 90%.

Verify actual fractions after tokenization.

### Dependency intervals

Introduce controlled delays between dependent agent requests.

Suggested values:

- Immediate.
- 100 ms.
- 500 ms.
- 1 second.
- 2 seconds.
- 5 seconds.

Evaluate whether competing requests reduce cache reuse while a workflow waits for its next agent stage.

Distinguish intentional dependency delays from serving latency.

### Cache pressure

Vary the active working-set size and number of distinct prefixes.

Observe:

- Cache utilization.
- Prefix-cache hit rate.
- Preemption.
- Recomputation.
- Queueing.
- TTFT degradation.
- Tail latency.
- Workflow completion rate.
- Fairness across workflows.

Do not assume high cache utilization is inherently bad.

Determine whether high occupancy causes measurable performance degradation or lost reuse.

### Experimental design

Do not execute a complete Cartesian product of every parameter.

Use a pilot to identify meaningful operating regions.

Freeze a finite representative experiment matrix before main execution.

Include:

- Low pressure.
- Moderate pressure.
- High pressure.
- Mixed workloads.
- Bursty workloads.

Use at least three independent workload repetitions per mandatory main configuration where feasible.

Deliverables:

- `docs/e1_concurrent_workflows.md`
- `docs/e1_cache_pressure.md`
- Workload traces.
- Concurrency and latency curves.
- Cache utilization measurements.

## 14. B08 — Cache Reuse, Eviction and Workflow Dependency Analysis

Investigate whether future cache demand is predictable from agent workflow structure.

Do not implement a new cache replacement algorithm yet.

### Reuse analysis

For each observable cache-compatible prefix, estimate:

- Time between consecutive accesses.
- Number of future accesses.
- Workflow stage.
- Agent role.
- Reuse distance.
- Prefix length.
- Potential prefill computation saved.
- Whether reuse occurred.
- Whether recomputation was necessary.

### Eviction analysis

Where direct cache-event telemetry exists, analyze actual eviction events.

Where direct telemetry is unavailable, use controlled probes and cache-hit changes to estimate retention behavior.

Clearly label inferred eviction or recomputation.

Do not present inferred events as directly observed engine internals.

### Questions

1. Are dependent agents likely to reuse the same prefix soon?
2. Does workflow execution order predict reuse?
3. Does agent role add information beyond ordinary recency and frequency?
4. Do long-running workflows lose useful cached prefixes before their next stage?
5. Are short workflows competing with long workflows for cache capacity?
6. Does native cache management already capture most available reuse?
7. Is there measurable headroom for workflow-aware cache management?

### Offline oracle

If trace resolution permits, implement an offline cache-retention simulator.

Compare conceptual policies:

- Recency-based retention.
- Frequency-based retention.
- Prefix-length-aware retention.
- Workflow-dependency-aware retention.
- Perfect-future-information oracle.

Model cache capacity and reusable token blocks correctly.

Label these as simulations.

Do not claim that a simulated policy has improved actual vLLM performance.

Validate the simulator against observed behavior before drawing quantitative conclusions.

The future-information oracle is an upper bound, not a deployable policy.

Deliverables:

- `docs/e1_cache_reuse_analysis.md`
- `docs/e1_eviction_analysis.md`
- `docs/e1_workflow_dependency_analysis.md`
- Optional offline cache simulator.

## 15. B09 — Statistics and Bottleneck Analysis

Analyze all mandatory experimental results.

### Performance metrics

Report:

- Mean/P50/P95/P99 TTFT.
- Mean/P50/P95/P99 workflow latency.
- Prefill and decode time where available.
- Request throughput.
- Workflow throughput.
- Cache hit rate.
- Cached-token fraction.
- KV Cache utilization.
- GPU utilization.
- Queueing time.
- Preemption and recomputation.
- Correctness.
- Failed requests.
- Timeout rate.

Define every metric precisely.

Distinguish request-level cache hit rate from token-level cache reuse.

Use actual measurements rather than assuming cache-hit percentage directly equals saved compute.

### Statistical treatment

Use independent workload repetitions as the primary unit for systems-performance uncertainty.

Use task-paired comparisons for correctness.

Report confidence intervals and measurement variability.

Do not treat every request within one shared-cache run as an independent experimental replication.

Randomize or counterbalance run order where feasible.

Record GPU thermal state, warm-up effects and serving configuration.

### Bottleneck decomposition

Determine whether observed latency is primarily caused by:

- Prefill.
- Decode.
- Queueing.
- Cache misses.
- Cache pressure.
- Recomputation.
- Workflow dependency delays.
- Controller overhead.

Identify the conditions under which caching provides limited benefit.

### Required figures

1. Single-GPU multi-agent architecture.
2. GPU memory allocation.
3. Cache hit rate versus shared-prefix length.
4. TTFT versus input length.
5. Cold versus warm cache.
6. TTFT versus concurrency.
7. Workflow latency versus concurrency.
8. Cache utilization versus concurrency.
9. Throughput versus cache pressure.
10. Cache reuse versus dependency delay.
11. Mixed-workload tail latency.
12. Cache reuse versus prompt organization.
13. Correctness versus prompt organization.
14. Offline retention-policy comparison, if qualified.

Generate all figures directly from result files.

Deliverables:

- `docs/e1_statistical_report.md`
- `docs/e1_bottleneck_analysis.md`
- Reproducible analysis scripts.
- Figures and tables.

## 16. B10 — Research Opportunities and Final Report

Create:

`docs/e1_final_report.md`

The report must distinguish:

### Established engineering results

Examples:

- Prefix caching avoids repeated compatible prefill computation.
- Shared model instances avoid duplicate model loading.
- Identical token prefixes can be reused.

These are not proposed novel contributions.

### New empirical observations

Report only findings supported by E1, such as:

- Workflow-dependent cache retention behavior.
- Cache competition between agent workflows.
- Dependency delay effects.
- Native caching limitations under mixed workloads.
- Differences between logical context sharing and actual token-prefix reuse.
- Observable performance headroom.

### Potential future research

Assess the feasibility of:

1. Workflow-aware cache retention.
2. Agent-dependency-aware scheduling.
3. Cache-aware admission control.
4. Multi-tenant cache isolation.
5. Adaptive cache allocation.
6. Cross-GPU cache transfer versus recomputation.

These are future research candidates, not automatically original contributions.

For each candidate, report:

- Observed motivating evidence.
- Existing competing methods.
- Remaining research gap.
- Required implementation changes.
- Expected experimental controls.
- Resource requirements.
- Reasons it might not be worthwhile.

Recommend the strongest next research question based on E1 results.

Do not automatically begin E2.

## 17. Mandatory Progress Reporting — ALWAYS

Before every block, immediately report:

- Block ID and name.
- Objective.
- Current ET timestamp.
- Original ETA.
- Revised ETA.
- Assigned resources.
- Planned workload.

Immediately after every block, send a user-visible report using the following format:

**BLOCK BXX COMPLETED**

| Item | Value |
|---|---|
| Status | PASS / FAIL / BLOCKED |
| Start time (ET) | Actual |
| End time (ET) | Actual |
| Initial ETA | Planned |
| Actual duration | Measured |
| Overall progress | Completed blocks / 10 |
| Overall elapsed time | Actual |
| GPU busy time | Measured or estimated |
| GPU idle time | Measured or estimated |
| Model requests | Actual |
| Failed requests | Actual |
| Input/output tokens | Actual |
| Cache hit rate | Observed |
| GPU utilization | Observed |
| Main findings | Summary |
| Problems and fixes | Summary |
| Next block | ID and name |
| Next block ETA | Revised |

After reporting, automatically proceed.

Do not wait for user confirmation.

For long-running blocks, provide progress approximately every 10 minutes where execution permits.

Report actual request completion counts, GPU utilization, elapsed time and revised remaining duration.

Never fabricate progress.

All human-facing timestamps must use America/New_York (ET).

Machine logs remain UTC ISO timestamps.

Distinguish wall-clock time, GPU busy time, CPU analysis time, idle time and overlapping blocks.

## 18. Persistent Execution and Recovery

Maintain:

- `results/e1/state.json`
- `results/e1/block_tracking.jsonl`
- `results/e1/request_manifest.jsonl`
- `results/e1/request_ledger.jsonl`
- `docs/e1_decisions.md`
- `docs/e1_progress.md`

Persist state before launching long-running jobs.

Record:

- Experiment configuration.
- Manifest checksum.
- Running process identity.
- Completed request IDs.
- Pending request IDs.
- Output locations.
- Original serving configuration.
- Current serving configuration.

On restart:

1. Load persisted state.
2. Identify actual running processes.
3. Reconcile completed requests.
4. Verify experimental configuration.
5. Resume incomplete work.
6. Continue through the final gate.

Do not depend exclusively on completion notifications.

Avoid unnecessary idle periods and duplicate requests.

## 19. Required Deliverables

- `docs/e1_literature_review.md`
- `docs/e1_environment_audit.md`
- `docs/e1_research_gap_matrix.md`
- `docs/e1_kv_cache_qualification.md`
- `docs/e1_metrics_registry.md`
- `docs/e1_workload_design.md`
- `docs/e1_no_cache_baseline.md`
- `docs/e1_native_prefix_caching.md`
- `docs/e1_shared_prefix_organization.md`
- `docs/e1_concurrent_workflows.md`
- `docs/e1_cache_pressure.md`
- `docs/e1_cache_reuse_analysis.md`
- `docs/e1_eviction_analysis.md`
- `docs/e1_workflow_dependency_analysis.md`
- `docs/e1_statistical_report.md`
- `docs/e1_bottleneck_analysis.md`
- `docs/e1_final_report.md`
- `docs/e1_gate_report.md`
- Reproducible multi-agent workload runner.
- Microbenchmark scripts.
- Exact prompt templates.
- Frozen experiment manifests.
- Raw request traces.
- Metrics collectors.
- Analysis scripts.
- Figures and tables.
- Unit and integration tests.
- Environment restoration report.

## 20. Final Gate G-E1

G-E1 requires:

- Exactly one GPU used for inference.
- Exactly one model instance serving at a time.
- No AWS calls.
- Successful KV Cache qualification.
- Valid no-cache baseline.
- Valid native prefix-caching experiment.
- Valid shared-prefix experiment.
- Concurrent workflow evaluation.
- Cache-pressure characterization.
- Reuse and retention analysis with documented telemetry limitations.
- Correctness evaluation.
- Reproducible experiment manifests.
- Complete resource accounting.
- Passing tests.
- Historical repository integrity.
- Original serving configuration restored.
- Complete block-level progress and timing reports.

Positive performance improvements are not required.

Novel scientific findings are not required.

G-E1 evaluates experimental completeness and integrity.

If mandatory experiments cannot be completed, report the gate as incomplete or blocked.

## 21. Final Constraints

Commit experiment code and documentation locally in the selected research workspace.

Create annotated tag:

`e1-single-gpu-pass`

Only create the tag if G-E1 passes.

Do not push to GitHub.

Do not start E2.

Do not start distributed experiments.

Do not modify vLLM source code.

Do not use gpu-node-2.

Do not use AWS.

Do not start RL training.

Execute continuously through G-E1.

Always report progress and actual time consumption after every block.

Continue automatically after reporting.

The purpose of E1 is to discover the real systems bottlenecks that justify future research.

Do not manufacture novelty.

END OF AUTHORIZATION
