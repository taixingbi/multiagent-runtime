# E1 B09: Statistical Report

Status: **complete (B09, 2026-12-04 17:44–17:49 ET).** Code: `src/e1/stats.py` and `scripts/b09_stats.py`. Outputs: `results/e1/tables/b09_*.json` and the figure CSVs in `results/e1/figures/`. Every number in the E1 documents can be regenerated with:

```
uv run python scripts/aggregate.py && uv run python scripts/b09_stats.py && uv run python scripts/figures.py
```

## Data included

| | Count |
|---|---|
| Valid runs (indexed in `results/e1/run_index.jsonl`, node-local) | 120 |
| Requests in the ledger | 10,284 |
| Failed or timed-out requests in valid runs | 0 |
| Excluded | B02a and the first five B05 runs (Wi-Fi jitter, E-D11); the B05 real run before the schema-order fix (E-D12); the sampler A/B diagnostic. All are archived in `results/e1/raw/_failed/` and never mixed into tables |

## Methods

- **Unit of replication for performance: the run.** Requests within one run share a cache and are not independent. Each performance condition has 3 runs with distinct seeds and documents. Point estimates are means over runs. CIs are 95% percentile bootstraps over runs (10,000 resamples, fixed seed 20261204), and differences are unpaired bootstraps of mean(B) − mean(A). With n = 3 a bootstrap has only 10 distinct resamples, so **these CIs describe run-to-run consistency and are not population inference**. Min and max over runs are reported alongside. Run-to-run spread was below 1% for almost every metric, which is why the CIs are narrow. The exceptions are W3 TTFT (concurrent prefills) and B07 E TTFT p95 (±10%).
- **Correctness: task-paired.** The same 120 tasks (60 GSM8K and 60 HotpotQA, fixed IDs) run under each condition. Tests are an exact two-sided McNemar test on discordant tasks plus a paired bootstrap CI of the accuracy difference. Each condition is one run at T = 0.
- **Multiple comparisons.** The layout comparison makes 3 tests against P0. None reaches p < 0.05 even uncorrected, so no correction changes any conclusion.
- **Percentiles** are linearly interpolated, per run, then averaged over runs.

## Results register

| Question | Comparison | Estimate [95% CI] | Verdict |
|---|---|---|---|
| Does APC help the original layout? | W2 P0 workflow latency, on − off | −147 ms [−161, −134] (−2.9%) | yes, but small |
| | W2 P0 TTFT p50, on − off | −56 ms [−57, −54] (−14%) | yes |
| Does APC change outputs? | W2 P0 real accuracy, on − off | +0.008 [0.000, +0.025]; McNemar 1/0, p = 1.0; 118/120 identical | no |
| Does layout matter with APC? | workflow latency, P1 / P2 / P3 − P0 | −470 / −478 / −524 ms, all CIs exclude 0 | yes |
| Does layout matter without APC? | same, APC off | +24 / +25 / +164 ms, all CIs exclude 0 | yes, slightly worse |
| APC gain by layout | workflow latency, on − off | P0 −2.9%, P1 −12.7%, P2 −12.9%, P3 −16.1% | gain depends on layout |
| Does layout change accuracy? | P1 / P2 / P3 − P0 | −0.033 [−0.125, +0.058] / −0.017 [−0.100, +0.075] / +0.067 [−0.025, +0.158]; p = 0.58 / 0.85 / 0.20 | not detected (n = 120) |
| Concurrency scaling (A) | workflows/s, 16 vs 1 concurrent | 1.232 vs 0.228 (5.4×) | sublinear |
| Pressure cliff (B) | workflows/s, 24 vs 16 concurrent, long documents | 0.462 vs 0.835 (−45%); reuse 0.170 vs 0.623 | yes, all 3 runs |
| Cross-workflow sharing (C) | workflows/s, shared fraction 0.9 vs 0 | 1.403 vs 0.940 (+49%) | yes |
| Delay under P3 with sharing (D) | reuse, 0–5 s delay | 0.794 at every delay | no loss (below capacity) |
| Size isolation (E) | TTFT p95, short vs long | 4.06 s (min–max 3.68–4.25) vs 4.79 s (4.70–4.83) | weak, no isolation |
| Native APC vs ideal (B08) | server reuse vs OPT simulation, below capacity | equal | no headroom |

## Power and limitations

- **Correctness power.** With about 25% of tasks discordant, detecting a 6.7-point accuracy difference at 80% power needs about 430 tasks, 3.6× E1's 120. P3's +0.067 is a hypothesis for a later experiment.
- **Three runs per performance condition.** This suffices for consistency, because spread is below 1%. Between-day or between-server variation is not sampled: everything ran on one GPU and one day, with two server restarts between the APC and no-cache phases. The APC on/off comparisons span a restart, so a few-percent server-instance effect cannot be excluded. The 3–7% cold-miss TTFT difference in B02 is within that range.
- **Fixed 64-token outputs for performance runs.** These isolate prefill and cache effects. With real, longer outputs, decode's share grows and the latency benefit of caching shrinks.
- **Eviction is inferred.** The `kv_block_*` histograms are absent, and `prompt_tokens_recomputed_total` stays at 0 under preemption.
- **Part D never reached capacity,** so the crossing of dependency delay with eviction is unmeasured.
- **Numerical non-determinism** at T = 0 (2/120 differing answers with APC on vs off) bounds how exactly correctness can be reproduced.
