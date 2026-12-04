# E1.5 — KV Cache Capacity Cliff Investigation

(User instruction received 2026-12-04 18:10 ET; recorded verbatim.)

## 1. Project Context

Continue research in the existing standalone repository:

`~/Documents/paper/platform3-multiagent-runtime/multiagent-runtime`

E1 has been completed successfully:

- Local commit: `446a4f8`
- Tag: `e1-single-gpu-pass`
- Gate G-E1: 17/17 checks passed
- 10,434 valid model requests, zero failed requests.

E1 revealed several important findings:

- Increasing concurrency from 16 to 24 workflows reduced throughput by 45%, despite GPU utilization remaining at 99%.
- KV cache capacity pressure and recomputation are suspected causes.
- Short-document workflows received little protection from long-document workflows.
- Optimized prompt layouts reduced workflow latency by 13–16% through prefix caching.
- The interaction between inter-agent delay and cache eviction remains unmeasured.

Preserve all E1 results, protocols, manifests, traces, reports, and Git tags unchanged.

## 2. Research Objective

Create a new exploratory experiment, E1.5, to investigate the unexpected KV cache capacity cliff observed in E1.

The objective is not simply to demonstrate that KV cache exhaustion reduces throughput. It is to understand whether a Multi-Agent Orchestrator can exploit workflow dependency information and predictable workload patterns to prevent performance collapse.

Research questions:

- RQ1: What causes the throughput collapse under high KV cache pressure?
- RQ2: How do agent dependencies and inter-agent delays affect cache retention and resource contention?
- RQ3: Can workflow-aware predictive scheduling outperform conventional admission control?
- RQ4: How much optimization is possible under different levels of serving infrastructure observability?

## 3. Experimental Scope

- Single GPU: gpu-node-1, RTX 3090.
- Same Qwen2.5-7B-Instruct model as E1.
- Reuse the existing vLLM serving infrastructure.
- Reuse E1 workloads, agent prompts, evaluation methods, and compatible experiment tooling.
- Sequential Planner → Executor → Verifier workflows.
- Preserve the E1 configuration as the reference baseline.
- No AWS or Bedrock calls.
- No multi-GPU experiments.
- No parallel or iterative workflow expansion in E1.5.
- Do not start E2.

## 4. Execution Blocks

### B00 — Literature Review and Protocol Preparation

CPU-only.

Review existing work on:

- KV cache capacity management.
- LLM inference preemption and recomputation.
- Cache-aware admission control.
- Multi-agent workflow-aware scheduling.
- Predictive resource allocation.
- Application-aware and black-box inference scheduling.

Investigate relevant systems, including vLLM, KVFlow, CacheBlend, and other verified related work.

Identify existing solutions and distinguish proposed contributions from prior work.

Create the E1.5 execution plan, experimental protocol, evidence requirements, baseline definitions, and stage gates.

Do not claim novelty without supporting literature evidence.

### B01 — Capacity Cliff Localization

Reproduce the E1 throughput collapse and identify its operating boundary.

Initial concurrency candidates:

`8, 12, 16, 18, 20, 22, 24, 28, 32`

Measure:

- Workflow throughput and goodput.
- End-to-end workflow latency.
- TTFT P50/P95/P99.
- Inter-token latency.
- KV cache occupancy.
- GPU utilization.
- Queueing time.
- Preemption counts.
- Prefix cache hit rate.

Use a pilot sweep followed by a frozen confirmatory matrix with at least three independent repetitions per selected condition.

Determine whether the cliff is reproducible and whether its location changes across workloads.

### B02 — Root Cause Investigation

Investigate whether KV cache capacity pressure causes the observed throughput collapse.

Independently vary:

- Available KV cache capacity.
- Input context length.
- Output token length.
- Workflow concurrency.

Control other serving parameters wherever possible.

Distinguish among:

- KV cache exhaustion.
- Cache eviction.
- Request preemption.
- Prefill recomputation.
- Decode contention.
- Scheduler queueing.

Validate telemetry before using it as evidence.

E1 identified a vLLM recomputation counter that incorrectly remained at zero. Do not rely on that counter.

Clearly distinguish directly measured events from inferred mechanisms.

Test whether increasing or decreasing available KV cache capacity shifts the throughput cliff.

### B03 — Agent Dependency and Cache Retention

Investigate multi-agent-specific cache behavior under resource pressure.

Vary inter-agent delays:

`0, 0.5, 1, 2, 5, 10 seconds`

Test under low, medium, and high KV cache pressure.

Measure:

- Cache reuse between dependent agents.
- Cache survival probability.
- Subsequent agent TTFT.
- Workflow completion time.
- Preemption and inferred eviction.
- Impact of competing workflows.

Compare sequential multi-agent workloads with appropriately matched independent-request workloads.

Determine whether workflow dependency information provides useful scheduling signals beyond ordinary request-level information.

### B04 — Resource Isolation and Noisy Neighbors

Construct mixed workloads containing short-document and long-document workflows.

Vary workload composition and offered load.

Measure:

- Per-class throughput and goodput.
- P95/P99 workflow latency.
- Slowdown relative to isolated execution.
- Cache hit rate by workload class.
- Starvation and fairness.
- Head-of-line blocking.

Determine whether long-context workflows disproportionately degrade short-context workflows.

Establish a reproducible isolation benchmark for later scheduler evaluation.

### Gate G-E1.5A — Characterization Review

Complete B00–B04 before implementing a new scheduler.

Summarize:

- Whether the capacity cliff is reproducible.
- Evidence supporting or rejecting the proposed causal explanation.
- Whether agent dependency information has predictive value.
- Whether resource isolation problems are reproducible.
- Which observations are genuinely multi-agent-specific.

Freeze findings and establish measurable acceptance criteria for the optimization experiments.

If the findings do not support a proposed mechanism, revise or abandon that mechanism rather than forcing a positive result.

### B05 — Workflow-Aware Predictive Scheduling

Design a lightweight Orchestrator-level scheduler based on validated findings from B01–B04.

Compare against strong baselines:

1. Native vLLM scheduling.
2. Fixed workflow concurrency limit.
3. Token-budget-based admission control.
4. KV cache occupancy threshold.
5. Adaptive concurrency control.
6. Workflow-aware predictive scheduling.

The proposed scheduler may use:

- Current workflow execution stage.
- Upcoming dependent agents.
- Estimated future input and output token demand.
- Shared-prefix reuse opportunities.
- Estimated KV cache pressure.
- Workflow waiting time and fairness constraints.

Start with simple heuristics. Do not introduce reinforcement learning unless simpler methods demonstrate a meaningful unresolved limitation.

Evaluate under matched offered workloads and resource budgets.

Include admission waiting time in end-to-end latency measurements. Count rejected, deferred, and incomplete workflows when calculating goodput.

Determine whether workflow-aware scheduling improves useful throughput, tail latency, and resource isolation beyond strong conventional baselines.

### B06 — Observability and Deployment Models

Evaluate the proposed scheduler under three information-access conditions.

**White-box**

- Access to validated serving-level telemetry.
- KV cache occupancy.
- Preemption and cache statistics.
- Workflow dependency information.

**Black-box**

- No internal KV cache or GPU telemetry.
- Request latency, TTFT, token usage, completion rate, and application-visible errors only.

**Application-aware black-box**

- Same serving visibility limitations as black-box.
- Additional application-level knowledge, including workflow topology, historical workload patterns, expected context lengths, and anticipated dependent requests.

Use the same local vLLM infrastructure to simulate these information restrictions.

Strictly prevent unavailable telemetry from leaking into black-box scheduling decisions.

Evaluate how much optimization is retained when internal serving information is unavailable.

This experiment should inform potential managed inference deployments such as Amazon Bedrock, but must not claim that simulated black-box results establish real Bedrock performance.

### B07 — Statistical Analysis and Final Report

Produce:

- Capacity cliff characterization.
- Root cause evidence.
- Cache retention analysis.
- Resource isolation results.
- Scheduler baseline comparisons.
- Observability comparison.
- Ablation studies.
- Confidence intervals and effect sizes.
- Negative results and limitations.
- Updated novelty assessment.
- Reproducibility documentation.
- Final E1.5 gate report.

## 5. Scientific Requirements

- Preserve E1 as an independent completed experiment.
- Store all E1.5 artifacts in separate namespaces.
- Separate pilot, diagnostic, mock, and confirmatory results.
- Freeze confirmatory manifests before execution.
- Use independent repetitions and appropriate run-level statistical analysis.
- Avoid cherry-picking successful workloads.
- Report unsuccessful hypotheses and negative findings.
- Do not treat GPU utilization as equivalent to useful computation.
- Do not assume that higher cache hit rates necessarily improve end-to-end workflow performance.
- Do not claim eviction or recomputation as directly measured unless supported by validated telemetry.
- Include scheduling overhead and application-side queueing in performance comparisons.
- Do not modify either source repository.

## 6. Execution Authorization

All routine operations required for E1.5 are pre-approved.

Begin with CPU-only preparation:

- Literature review.
- Review of E1 traces and reports.
- Protocol design.
- Experiment manifests.
- Implementation.
- Mock tests and validation.
- GPU execution time estimates.

Before GPU execution:

- Verify gpu-node-1 ownership and availability.
- Verify no competing experiments or in-flight requests.
- Verify serving configuration.
- Validate telemetry.
- Save the original server configuration.
- Pass all preflight checks.

Proceed automatically between successful blocks.

Stop if a scientific gate fails, GPU ownership is uncertain, or a material scope change is required.

Restore the original vLLM serving configuration after GPU experiments.

## 7. Progress and Time Reporting

After every block, report:

- Block status: PASS, FAIL, or BLOCKED.
- Actual start and end time in ET.
- Initial ETA versus actual duration.
- CPU execution time.
- GPU reservation time.
- GPU measured experiment time.
- Idle, diagnostic, and discarded time.
- Valid and failed model requests.
- Key findings.
- Generated artifacts.
- Deviations and limitations.
- Remaining blocks and updated ETA.

Maintain persistent execution state and progress logs so the research can resume safely after context resets.

Use local Git commits at meaningful milestones.

Do not push to GitHub.

Do not delete E1 artifacts.

Do not start E2.

Start E1.5-B00 now and continue automatically through the authorized execution blocks.
