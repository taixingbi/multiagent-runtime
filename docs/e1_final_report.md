# E1 Final Report: Single-GPU Multi-Agent KV Cache Characterization

Platform 3 (multiagent-runtime), experiment E1. Executed 2026-12-04, 10:25–17:51 ET. Gate G-E1: **PASS** (`docs/e1_gate_report.md`).

## Question

Where do multi-agent LLM workflows waste work on one GPU, and is the KV cache the bottleneck? E1 characterises an existing serving setup without changing it. There is no new method and no change to vLLM.

## Setup

| | |
|---|---|
| Hardware | gpu-node-1: RTX 3090, 24 GiB; one GPU, one model instance |
| Serving | vLLM 0.17.1, Qwen2.5-7B-Instruct fp16, max length 4,096, memory utilisation 0.80, chunked prefill (2,048-token budget), automatic prefix caching (APC) on or off |
| KV pool | 74,592 tokens (4,662 blocks × 16), 3.98 GiB, 56 KiB/token (fig 2) |
| Agents | MultiAgentFailBench v1 Planner → Executor → Verifier, vendored and hash-pinned, with JSON-schema outputs |
| Workloads | W1 single agent; W2 chain; W3 fan-out; W4 independent concurrent chains; W5 chains with cross-workflow shared documents; W6 multiple candidates |
| Layouts | P0 original (role first); P1 shared-first; P2 explicit shared/role sections; P3 append-only transcript |
| Tasks | synthetic documents with 64 fixed output tokens (performance); 60 GSM8K + 60 HotpotQA (correctness) |
| Client | runs on the node, against localhost (E-D11) |

**Architecture (Fig 1).**

```
 run_block.py (Mac) --rsync/ssh--> gpu-node-1: run.py ──HTTP localhost:8000──> vLLM (one instance, APC on|off)
   frozen manifests                  workflow engine (P→E→V,                    KV pool 74,592 tok
   sha-checked                        W1–W6, layouts P0–P3)                     /metrics ─┐
                                     telemetry: 1 s /metrics poller, nvidia-smi ◀────────┘
                                     ledger: one row per request (TTFT, cached tokens, deps)
   fetch ◀────────────────────────── results/e1/raw/<run>/  →  aggregate → b09_stats → figures
```

## Findings

1. **Below capacity, vLLM's APC captures all the reuse that exists.** Server reuse equals the token-level bound and an OPT replay (B08). Retention policy has no headroom there.
2. **How much reuse exists depends on prompt layout, not on the cache.** Under P0 each role's template comes first, so reuse is a constant ≈205 tokens per request (6–29% of input), and the shared documents are never reused. P1, P2 and P3 reach 0.58, 0.59 and 0.65 (B05/B06).
3. **Caching saves prefill, but decode dominates.** In P0, APC saves 3% of workflow time. Combined with a shared-first layout it saves 13–16%, and cuts TTFT 2.8–4.6×. Without APC the new layouts are 0.5–3% slower. Decode is 76–88% of request time below capacity (B04/B06/B09).
4. **The layouts cost no measurable accuracy.** Across 120 tasks no layout differs significantly from P0; P3 is +6.7 points, p = 0.20, a hypothesis only. APC does not change outputs: 118 of 120 answers are identical, p = 1.0.
5. **Concurrency is compute-bound until the pool fills.** Throughput is 5.4× at 16 concurrent workflows, reuse is unchanged, and nothing is evicted (B07 A). Sharing documents across workflows adds +49% throughput and shrinks KV use 3× (B07 C).
6. **Over capacity there is a cliff.** With long documents, going from 16 to 24 concurrent workflows lowers throughput by 45% and multiplies median latency by 3.2. Reuse falls from 0.62 to 0.17, and to 0.02 at 32. About 150–200 k prefix tokens per run are recomputed while the GPU reads 99% busy (B07 B).
7. **Eviction mechanism (inferred).** Dependent requests wait 3–10 s for admission, and their parents' finished blocks are reclaimed in the meantime. 75–100% of dependent requests lose their prefix. Client-side delay up to 5 s costs no reuse below capacity. Preemptions (≤6 per run) do not account for the loss. vLLM's own counters show none of this: there are no `kv_block_*` histograms and the recompute counter reads 0 (B08).
8. **There is no size isolation.** Short-document workflows inherit long ones' tail latency: p95 TTFT 4.1 vs 4.8 s (B07 E).

## Bottlenecks that justify future work

These are ranked; details are in `docs/e1_bottleneck_analysis.md`.

1. **KV capacity under multi-agent concurrency.** Candidate directions: workflow-aware retention (protect a parent's blocks until its dependents are admitted) and footprint-aware admission control. These are evaluated only under pressure, where B08 shows the loss.
2. **Decode cost.** Caching cannot address it. It bounds every caching gain below capacity.
3. **Prompt layout.** The cheapest fix is a 5–6× reuse gain at no measured accuracy cost.
4. **Scheduling fairness** between short and long workflows.

Each needs its own authorised experiment (E2 or later); none was started.

## Resources

| | |
|---|---|
| Wall-clock | 10:25–17:51 ET (7 h 26 min), including ≈3 h 25 min idle with no E1 work: waiting for gpu-node-1 and a late release notification, 107 min; agent context reset 16:06–17:44, 98 min |
| Measured GPU run time (valid) | 103 min: 120 workflow runs 100.4 min, plus B02 microbenchmarks 2.5 min |
| GPU block time held by E1 | ≈2 h 10 min, including per-run reset, sync and fetch, the B07 pilot and the freeze |
| Discarded or diagnostic GPU time | ≈15 min: Wi-Fi-contaminated B02a and B05a, sampler A/B diagnostic, the B05 real run before the schema fix |
| GPU idle while E1 held the node | ≈20 min: hung launch sessions during the restart and the restore (E-D14/E-D15) |
| Requests | 10,434 valid (10,284 workflow, 150 microbenchmark), 0 failed |
| Tokens | 22.67 M input (13.04 M served from cache, 57.5%), 0.70 M output |
| Runs | 122 of 122 manifest runs; 5 archived invalid attempts in `results/e1/raw/_failed/` |

## Limitations

- **One GPU, one model, one day.** The APC on/off comparisons span a server restart.
- **Fixed 64-token outputs in the performance runs.** With real output lengths, decode's share would grow.
- **Eviction is inferred.** vLLM exposes no block-level events in this configuration.
- **B07 D stayed below capacity,** so delay × eviction is unmeasured.
- **Correctness has n = 120 per condition,** with low power for differences under about 10 points.
- **The cache simulator is validated only below capacity.**

## Reproduce

```
uv run python scripts/aggregate.py && uv run python scripts/b09_stats.py && uv run python scripts/figures.py
```

GPU runs: `scripts/run_block.py <manifest>` after `scripts/preflight.py --live`. Documents: B02 `e1_kv_cache_qualification.md`; B04 `e1_no_cache_baseline.md`; B05 `e1_native_prefix_caching.md`; B06 `e1_shared_prefix_organization.md`; B07 `e1_concurrent_workflows.md` and `e1_cache_pressure.md`; B08 `e1_cache_reuse_analysis.md`, `e1_eviction_analysis.md` and `e1_workflow_dependency_analysis.md`; B09 `e1_statistical_report.md` and `e1_bottleneck_analysis.md`; decisions `e1_decisions.md` (E-D01–E-D15).

## Housekeeping (optional, not done)

The node holds E1's code copy, `~/e1_runner/`, and E1's launch logs, `~/vllm_e1_*.log`. Both can be deleted. They are left in place because no removal was requested.
