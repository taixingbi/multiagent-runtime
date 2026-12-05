# E1.5 Gate G-T: Telemetry Validation

Status: **PASS** (2026-12-04, 18:29–19:00 ET; gpu-node-1, measured against localhost). Data: `results/e1_5/raw/diag/`, `results/e1_5/tables/gt_report.json`. Decisions: E15-D04, D11, D12, D13.

## Design

- **Flags off, S-orig:** the original command; manifest GT_orig, 18:29–18:41 ET.
- **Restart into S-obs:** the original command plus `--kv-cache-metrics` and `--kv-events-config` (ZMQ on tcp://127.0.0.1:5557), 18:41:11–18:41:37 ET. The pool was unchanged at 74,592 tokens (4,662 blocks).
- **Flags on, S-obs:** manifest GT_obs, the same seeds (101–103), 18:42–18:54 ET.

The workload is WL-A (P2, 2,400-word documents, 64 output tokens) in a sustained closed loop at c = 16 (48 workflows) and c = 24 (72 workflows).

## 6.1 Overhead (paired by seed; mean of 3)

| | Throughput, on vs off | TTFT p50, on vs off | Cached tokens | Preemptions |
|---|---|---|---|---|
| c = 16 | −0.6% | +0.5% | identical | 0 / 0 |
| c = 24 | −0.3% | +0.4% | within 3% | within ±1 per pair |

The flags do not measurably change behaviour; the criterion was ±3%.

## 6.2–6.3 Event consistency and loss

GT_obs recorded **no events**. vLLM 0.17.1's publisher binds only for wildcard endpoints and otherwise connects, and the subscriber also connected (E15-D12). With the subscriber binding instead, GT_events recorded the following (new seeds 104, 105 and 111):

| Run | Batches | Seq gaps | First event | Stored | Removed | Re-stored | Peak cached blocks |
|---|---|---|---|---|---|---|---|
| probe, WL-C c = 1, 4 workflows | 60 | 0 | AllBlocksCleared | 633 | **0** | 0 | 633 |
| WL-A c = 16 | 451 | 0 | AllBlocksCleared | 12,130 | 7,517 | 0 | 4,641 ≤ 4,662 |
| WL-A c = 24 | 605 | 0 | AllBlocksCleared | 46,183 | 41,541 | 27,983 | 4,642 ≤ 4,662 |

No `BlockRemoved` named an unknown hash.

## 6.4 Residency histograms

`kv_block_lifetime` and `idle_before_evict` counts are present: 68–86 samples per run at c = 16, 415–432 at c = 24, and 0 in the probe. They are sampled at 1%, so they are used descriptively only.

## First direct evidence (diagnostic runs; confirmatory data follow in B01–B03)

| WL-A | c = 16 | c = 24 |
|---|---|---|
| Steady-state throughput (workflows/s) | 0.850 | 0.414 |
| Dependent requests joined to their parent's blocks | 96 | 144 |
| … parent prefix intact | **96 (100%)** | 0 |
| … parent blocks evicted *before* the child was submitted | 0 | 0 |
| … parent blocks evicted *while the child waited* (submitted, before first token) | 0 | **144 (100%)** |
| Tokens recomputed after eviction (re-stored blocks × 16) | 0 | 447,728 (60% of 742,787 input tokens) |
| Served from cache | 309,072 (62%) | 16,816 (2.3%) |
| Preemptions | 0 | 16 |

At c = 16 there are 7,517 removals, but they are of blocks never needed again, so they cost nothing.

At c = 24 every dependent request's parent prefix was evicted while that request waited in the server's queue, never before it arrived. This confirms, now as a direct measurement, the mechanism E1 inferred: **eviction during admission queueing**. Client-side delay before submission plays no role here. These are diagnostic runs (n = 1 per condition); B01 and B03 provide the replicated confirmation.
