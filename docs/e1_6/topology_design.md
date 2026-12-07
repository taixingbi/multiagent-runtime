# E1.6 Architecture and Topology Design

Status: implemented and tested offline (mock backend), 2026-12-07 P0. No GPU was used.

## Reuse

| Component | Source | Use in E1.6 |
|---|---|---|
| Agents: MAFB v1 Planner / Executor / Verifier, JSON contracts, final-answer rule | `src/e1/roles.py` (vendored, sha-pinned) | unchanged |
| Layout text (COMMON, shared-first context, MAFB input) | `src/e1/prompts.py` | reused by `src/e16/prompts.py` |
| Streaming client: TTFT, `cached_tokens`, `ignore_eos` fixed length; mock with an APC model | `src/e1/client.py` | unchanged |
| Synthetic documents and real tasks (60 GSM8K + 60 HotpotQA) | `src/e1/tasks.py`, `data/e1/` | unchanged; synthetic tasks use 8 documents so they partition for k ∈ {2, 4, 8} |
| Evaluator: math EM, QA EM/F1, role adherence | `src/e1/evaluate.py` (the only reader of references) | B05 quality |
| GPU sampler (nvidia-smi), /metrics poller, metric deltas | `src/e1/telemetry.py` | 100 ms GPU sampling and a 0.25 s poll instead of E1's 500 ms / 1 s |
| Node-local runner, manifests with sha256, tracking, preflight, segment script | `scripts/e15s_run_block.py`, `e15s_preflight.py`, `e15s_segment.sh` | copied to `e16_*` at B00-I, after approval |
| Serving control and restore | `scripts/serve_ctl.sh` | not needed: the study runs on S-orig as restored |

## New code (P0)

- `src/e16/prompts.py`: E1's P0, P2 and P3 layouts, generalised from one pass to an ordered workflow history.
  - A single pass is message-identical to E1's `build_messages`; this is unit-tested for all three layouts.
  - History entries carry the private note they were issued with, so P3 transcripts stay strictly append-only. This is tested; P0 found one bug here, which is now fixed.
- `src/e16/topology.py`: the topologies, the per-request ledger, the per-workflow summary and the single-session sequencer.
- `scripts/e16_run.py`: one run is N workflows strictly one after another. The prefix cache is reset before each workflow, so every workflow starts cold and only **intra-workflow** reuse is measured. The run uses the E1 samplers.
- `tests/test_e16.py`: 17 tests (see "Tests").

## Topologies

```
T1  P ──► E ──► V                                   (E1 W2)
T2  P ──► E1 ┐
      ├─► E2 ┤──► V (sees all k candidates)         (E1 W6, generalised)
      └─► Ek ┘
T3  P ──► E ──► V ──► E' ──► V' ... (n rounds)       (new; round > 1 sees the previous candidate + verdict)
```

| Parameter | Values | Meaning |
|---|---|---|
| T2 `k` | 2, 4, 8 | fan-out width |
| T2 `mode` | decompose / redundant | *decompose*: branch i gets the note "carry out part i of the plan", and in matched mode E/k tokens. *redundant*: k independent sampled candidates, T = 0.7 with distinct seeds (E1 W6), natural regime |
| T2 `context` | shared / partition | *shared*: every branch sees all documents. *partition*: branch i sees documents part i. The verifier always sees everything |
| T3 `n` | 1, 2, 3 | fixed rounds. Adaptive termination is out of scope |
| `matched` | yes / no | fixed-length mode. *yes*: workflow totals (P, E, V) are split over branches or rounds. *no*: every branch or round gets the full per-call budget (natural growth) |
| layout | P0 role-first, P2 sections, P3 append-only | P3 is the default (E1: highest reuse and accuracy). P0 and P2 are controls (B03, B04) |

**Revision prompt (T3, rounds > 1).** The executor gets its own MAFB template plus one private line: "Revise your previous answer using the Verifier's feedback above." This is a deviation from MAFB, which has no revision role, and it is recorded.

**Matched work.** Fixed-length outputs use `ignore_eos` + `min_tokens` (E1 synthetic mode, no JSON schema):
- every topology generates exactly the same total output tokens (tested);
- every topology sees the same documents and the same task.

What differs, unavoidably, and is reported per workflow:
- number of calls: T1 3; T2 k + 2; T3 2n + 1;
- critical-path length (depth): T1 3, T2 3, T3 2n + 1;
- input tokens: T2 sends the context k times, T3 re-reads a growing context;
- verifier input: T2's verifier sees k candidates of E/k tokens each, about the same total as T1's single candidate.

## Records

`request_ledger.jsonl`, one row per request:
- the E1 fields: tokens, `cached_tokens`, `t_start` / `t_first` / `t_end`, TTFT, status;
- graph fields: `node`, `role`, `depth`, `branch`, `iteration`, `depends_on`, `topology`, `layout`;
- `inflight_at_start`, the number of this workflow's requests in flight.

`workflows.jsonl`, one row per workflow:

| Field | Definition |
|---|---|
| `wall_s` | end-to-end latency |
| `critical_path_s` | longest chain of request service times through the dependency graph |
| `orchestration_s` | wall − critical path: client and barrier overhead |
| `busy_s` | sum of request service times |
| `n_calls`, `depth`, `peak_inflight` | graph shape as executed |
| input / output / cached token totals | per workflow |

GPU and engine records per run:
- `gpu.csv`: utilization, memory, power, SM clock and temperature, every 100 ms;
- `metrics_ts.jsonl`: KV usage, running / waiting, every 0.25 s;
- `metrics_delta.json`: server histograms per run (queue, prefill, decode time).

## Derived metrics (defined now, computed in B00 analysis)

| Metric | Definition |
|---|---|
| Effective decode batch | mean number of this workflow's requests in their decode phase (from `t_first` / `t_end`), time-weighted over the workflow |
| Decode tokens/s per workflow | Σ output tokens / wall |
| GPU time per workflow | wall time; the GPU is exclusive in a single session. Also reported: GPU-busy seconds = ∫ utilization.gpu dt |
| Prefill tokens | Σ (input − cached); prefix-cache hit rate = Σ cached / Σ input, from the ledger (the counters failed validation under pressure in E1.5s G-T2) |
| KV peak | max polled `kv_cache_usage_perc`, cross-checked by a ledger upper bound: Σ (input + output) of overlapping requests / pool |
| Amdahl decomposition | wall split into planner, executor phase (first executor start → last executor end) and verifier |

## Tests (`tests/test_e16.py`, 17)

- single-pass messages equal E1's for P0, P2 and P3;
- integer splits and document partitions preserve totals;
- matched work: equal output totals for T1, T2 (k = 2, 4, 8, partition) and T3 (n = 2, 3), and the call counts;
- unmatched loops grow work;
- P3 loops are append-only (each request extends the previous one by exactly the previous output);
- fan-out dependency edges, real overlap (peak in-flight ≥ 2), and critical path ≤ wall and < busy;
- partitioned branches see only their own documents, while the verifier sees all;
- redundant mode samples at T = 0.7 with the JSON schema;
- spec validation and labels.
