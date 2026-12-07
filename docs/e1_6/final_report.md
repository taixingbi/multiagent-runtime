# E1.6 Final Report: Single-GPU, Single-Session Multi-Agent Workflow Topology Characterization

2026-12-07. Platform 3, `multiagent-runtime`.
- **Setup:** Qwen2.5-7B-Instruct, vLLM 0.17.1 on one RTX 3090 (gpu-node-1). S-orig serving configuration: APC on, max-model-len 4,096, gpu-memory-utilization 0.80.
- **Scope:** one workflow at a time, one session.
- **Protocol:** `experimental_protocol.md`. Decisions: T16-D01 to T16-D14 (`decisions.md`).
- **Tables:**
  - `results/e1_6/tables/main.json`, plus `main_B0x.json` per block (confirmatory);
  - `b05.json` (natural regime);
  - `b00.json`, `freeze.json` (pilot);
  - `x01.json` (exploratory hybrid).

## 1. What was run

| Block | Purpose | Runs | Workflows | Start–end (ET) | GPU wall | Failed |
|---|---|---|---|---|---|---|
| B00 | validation + pilot | 19 | 138 | 08:43:57–09:19:58 | 0.60 h | 0 |
| X01 | T4 hybrid pilot (exploratory) | 6 | 60 | 09:20:29–09:38:18 | 0.30 h | 0 |
| B01 | matched work: T1, T2k2, T2k4, T3n2, T3n3 (D-heavy) | 15 | 300 | 09:40:35–11:25:44 | 1.75 h | 0 |
| B02 | fan-out scaling: T2k8 heavy; T1, T2k2/4/8 light | 15 | 300 | 11:26:23–12:05:55 | 0.66 h | 0 |
| B03 | loops, unmatched work: T1, T3n2u, T3n3u × P0/P3 | 18 | 360 | 12:06:39–13:49:45 | 1.72 h | 0 |
| B04 | context (partition vs shared) and prompt layout | 15 | 300 | 13:50:23–15:16:40 | 1.44 h | 0 |
| B05 | natural regime, 120 real tasks, quality | 3 | 360 | 15:17:17–16:16:30 | 0.99 h | 0 in the kept runs (one attempt retried; see below) |

- **Totals:** 91 runs (63 confirmatory, 3 natural, 19 pilot, 6 exploratory) and 1,818 workflows. No kept run has a failed workflow.
- **One retried attempt.** B05's T2k4r failed its first attempt (15:29:59–15:43:56). One of 720 requests (`executor_3` of task gsm8k_test_000092) got `Connection reset by peer` from the node-local vLLM server, so the run exited with rc 2.
  - The vLLM log has no error or warning in that window, and the server kept serving. The cause is not identified; a client-side keep-alive race is likely.
  - Under the runner's single-retry rule (set before B00), the attempt was moved to `results/e1_6/raw/_failed/B05_nat_T2k4r_s911_204356/` and rerun. The rerun (15:43:58–15:57:47) completed 120/120.
  - The failed attempt is kept for audit and is not analysed. No confirmatory (B01–B04) run failed.
- **GPU time:** 7.5 h of exclusive GPU wall time, of which 6.6 h was the B01–B05 segment.
- **Energy:** B01–B05 drew 1.92 kWh on the GPU board (B01 0.54, B02 0.19, B03 0.53, B04 0.44, B05 0.22).
- **Serving configuration:** S-orig the whole time, with no server restart. Preflight (P1–P6, including the live length replay) passed before every block and again at the end (`results/e1_6/preflight/2026-12-07T211809+0000.json`).
- **Run plan:** no runs were repeated, trimmed or added after the freeze. Pilot and exploratory runs were never pooled with confirmatory ones.

## 2. Pre-registered hypotheses (B01–B04, seeds 911–913, unit = run of 20 workflows)

**How to read the tables.**
- Ratios are median workflow wall time against T1 at the same work point, computed per seed and then averaged over seeds (mean, t95 with df = 2).
- Seed-to-seed spread is very small: per-seed ratios agree to within 0.003. Intervals are therefore narrow, and effects of 1% are statistically clear. The decision rules' magnitude thresholds do the deciding.

| H | Contrast | Result | Rule | Verdict |
|---|---|---|---|---|
| H1 | T2k4 / T1, D-heavy | **0.391** [0.389, 0.393] | ≤ 0.60 and upper CI < 0.80 | **supported** |
| H2 | (a) light − heavy at k = 4; (b) k = 8 gain / k = 4 gain | (a) **0.213**; (b) **0.497** | (a) ≥ 0.15 and (b) < 0.5 | **supported** (b only just) |
| H3 | T3n2 / T1, T3n3 / T1, D-heavy | **1.006** [1.001, 1.010]; **1.012** [1.008, 1.017]; p_Holm 0.028, 0.015 | both ≥ 1.05 | **inconclusive** by rule; the predicted magnitude is not met |
| H4 | KV usage peak, all 63 runs | gauge max **0.060**; ledger upper bound max 0.203 | every peak < 0.50 | **supported** |
| H5 | cached fraction P3 − P0, loops | n = 2: **+0.400** [0.389, 0.411]; n = 3: **+0.298** [0.293, 0.302]; p_Holm < 1e-4 | ≥ 0.20, CI > 0 | **supported** |
| H6 | partition / shared; P0 / P3 (T2k4, D-heavy) | **1.056** [1.054, 1.057]; **1.047** [1.045, 1.049] | |r − 1| < 0.10, CI inside ±0.15 | **supported** (equivalence margin); the small costs are real and are reported |

## 3. Findings

### 3.1 Parallel fan-out is the only topology effect of practical size (RQ1, RQ4)

Matched output tokens. The decomposition is wall ratio = demand ratio × structure ratio, using the cost model frozen in B00 (R² = 0.99996).

| Point | Topology | Wall / T1 | Demand / T1 | Structure / T1 | Effective decode batch | Energy per workflow / T1 |
|---|---|---|---|---|---|---|
| D-heavy (E = 1,024) | T2k2 | 0.592 | 1.005 | 0.589 | 1.73 | 0.59 |
| | T2k4 | 0.391 | 1.008 | 0.388 | 2.72 | 0.38 |
| | T2k8 | 0.291 | 1.014 | 0.287 | 3.85 | 0.28 |
| D-light (E = 256) | T2k2 | 0.734 | 1.009 | 0.727 | 1.40 | 0.72 |
| | T2k4 | 0.604 | 1.017 | 0.594 | 1.74 | 0.59 |
| | T2k8 | 0.540 | 1.034 | 0.522 | 2.00 | 0.52 |

**Mechanism.**
- Splitting E across k branches leaves total demand almost unchanged: input tokens rise 1.3–3.3×, but most of the extra input is cached, so uncached tokens rise only 1.15–1.27×.
- The k decodes then run in one batch. Decode throughput per token barely degrades on this GPU at batch ≤ 8: 48.7 → 82 → 124 → 167 tok/s.

**Why the gain shrinks:**
- **Amdahl limit.** The planner (128 tokens) and verifier (64 tokens) stay serial. The limit therefore hits D-light much sooner: 256 parallelisable tokens out of 448, against 1,024 out of 1,216 for D-heavy. That gap is H2(a).
- **Diminishing returns.** Going from k = 4 to k = 8 recovers about half of what going from k = 2 to k = 4 did (H2(b) = 0.497; the threshold was 0.5).

**Energy and power.**
- Energy per workflow falls almost in proportion to wall time. Board power is about flat (303–310 W), so the GPU is near full power whether it decodes 1 or 8 sequences.
- On this GPU, fan-out is therefore an efficiency gain as well as a latency gain: about 2.6× less energy per workflow at k = 4 (D-heavy).

**Orchestration and the critical path.**
- Orchestration overhead (wall − critical path) is ≤ 3 ms per workflow everywhere.
- The critical-path ratio equals the wall ratio to 3 decimals. All of the latency is GPU service time.

### 3.2 Loops cost what their extra work costs, and nothing more (RQ1, RQ4)

**Matched work (B01).**
- Splitting the same output budget over 2 or 3 executor/verifier rounds costs 0.6% and 1.2% more wall time. Structure ratios are 1.001–1.002, and the rest is demand (more prefill).
- The prediction that loops would be ≥ 5% slower (H3) is not borne out. The overhead exists (CI excludes 1, n3 > n2) but is an order of magnitude smaller than predicted.
- With APC and the append-only layout, re-reading the growing transcript is almost free: the cached fraction rises from 0.60 (T1) to 0.77 (n = 2) and 0.83 (n = 3).

**Unmatched work (B03; each round adds a full E + V).**
- Wall time is 1.68–1.70× (n = 2) and 2.35–2.41× (n = 3) of T1.
- Structure ratios are 1.000–1.004, so the slowdown is entirely added demand. Planning a loop is planning its tokens.

### 3.3 KV cache is not a constraint for one workflow (RQ2)

- The highest KV usage observed in any confirmatory run was 6.0% of the 74,592-token pool, in T2k4 partition. Even the ledger's no-sharing upper bound peaks at 20% (T2k8).
- A single workflow of this size cannot exhaust KV on this setup, even at fan-out 8. The batching gain in §3.1 is therefore bounded by decode compute, not memory.
- This caps what can be said: KV pressure, preemption and the cache-thrash behaviour seen in E1.5 belong to multi-session serving, which is outside this study.

### 3.4 Prompt layout and shared context are second-order (RQ3, RQ5)

**Layout.** P3 (append-only transcript) vs P0 (role-first instructions) changes the cached fraction a lot but wall time only a little:

| Comparison | Cached fraction (P3 vs P0) | Wall (P0 / P3) |
|---|---|---|
| T2k4, D-heavy (B04) | 0.74 vs 0.45 | 1.047 |
| T3n2, D-heavy (B04) | 0.77 vs 0.37 | 1.022 |
| T3n2u loop (B03) | 0.78 vs 0.38 | 1.027 |
| T3n3u loop (B03) | 0.84 vs 0.54 | 1.018 |

- P2 (sections) is indistinguishable from P3: 0.999 and 1.001.
- Why it is small: prefill is a small part of each request. Fitted b = 0.18 ms per uncached token, against c = 20.1 ms per output token, so 1,000 extra uncached prompt tokens cost about as much as 9 output tokens.
- H5 (the cache effect) and H6 (the latency effect is within ±10%) are both supported, and they are consistent with each other.

**Shared vs partitioned context.**
- Giving each branch only its document slice (T2k4p) cut input tokens (1.30× vs 1.86× of T1) but lost prefix sharing: the cached fraction fell from 0.74 to 0.26. Uncached tokens went *up* (2.42× vs 1.22×).
- Net: partition is 5.6% slower and uses 6.6% more energy.
- On an APC engine, "give each agent less context" can be a pessimisation when the context is a shared prefix.

### 3.5 Natural regime, real tasks (B05; one seed, 120 tasks; descriptive)

| Topology | Median wall | Wall / T1 | Demand / T1 | Structure | Energy / T1 | Accuracy | Math / QA | vs T1 (only this / only T1 correct; McNemar p) |
|---|---|---|---|---|---|---|---|---|
| T1 | 5.16 s | 1 | 1 | 0.99 | 1 | 73.3% | 85.0 / 61.7 | — |
| T2k4r (4 redundant executors, T = 0.7, majority vote) | 5.65 s | 1.095 | 2.05 | 0.54 | 1.11 | 75.0% | 90.0 / 60.0 | 6 / 4; p = 0.75 |
| T3n2 (one revision round) | 8.11 s | 1.572 | 1.56 | 0.99 | 1.62 | 70.0% | 90.0 / 50.0 | 4 / 8; p = 0.39 |

- **Quality gate:** passes for all three (extractable 100%, verifier JSON parsed 100%, every workflow terminated).
- **Redundant fan-out:** about doubles the work, but batching absorbs almost all of it. Latency rises 9.5% and energy 11%.
- **One revision round:** costs 57% more latency in proportion to its extra work.
- **Quality:** neither topology changed accuracy detectably. The protocol's power note applies: with n = 120 and one seed, differences under about 10 points cannot be resolved. The QA drop under T3n2 (61.7 → 50.0) is the largest cell difference. It is a hypothesis for a powered follow-up, not a finding.

### 3.6 Hybrid T4 (X01, exploratory, seed 902; not confirmatory)

T4 composes multiplicatively:

| Hybrid | Observed | Predicted (T2 ratio × T3 ratio) |
|---|---|---|
| T4k4n2 | 0.400 | 0.393 |
| T4k2n2 | 0.601 | 0.596 |

- P0 / P3 for T4 = 1.028, in line with the layout effect above.
- No separate T4 mechanism was found.

## 4. Answers to the research questions

- **RQ1 (latency):** fan-out cuts matched-work latency to 0.59 / 0.39 / 0.29 of sequential (k = 2 / 4 / 8) with heavy executor output, and to 0.73 / 0.60 / 0.54 with light output. Loops cost their added tokens; at matched work they cost +0.6–1.2%.
- **RQ2 (GPU and KV):**
  - Effective decode batch tracks k (1.7 / 2.7 / 3.8).
  - KV is ≤ 6% (gauge) for any single workflow.
  - nvidia-smi utilization reads 86–95% in every block and does not discriminate between topologies. Effective batch, decode tok/s and energy per workflow are the informative GPU measures.
- **RQ3 (prefix reuse, cumulative tokens):** an append-only transcript raises the cached fraction by 0.30–0.40 over role-first prompts. The latency value of that is 2–5%, because decode dominates.
- **RQ4 (matched-work efficiency):** topology effects are almost purely structural. Demand ratios were 1.005–1.03 at matched work, so the matched-output design did isolate topology. Fan-out also reduces energy per workflow almost one for one with latency.
- **RQ5 (shared vs independent context):** shared full context beats partitioned slices by 5.6% under APC, because of prefix reuse.

## 5. Limitations

- **One model, one GPU.** A 7B model on a 24 GB RTX 3090 with S-orig. The batching headroom behind §3.1 is specific to this decode-bound regime; larger models or GPUs near their compute limit will flatten the fan-out curve.
- **Single session.** Nothing here says how topologies interact under multi-tenant load, where fan-out's extra concurrent requests compete for KV and batch slots (E1.5 territory). Excluded by scope.
- **Mostly synthetic outputs.** B01–B04 use fixed-length outputs (ignore_eos). Latency and resource results are exact for those token counts but say nothing about quality. Quality comes only from B05: one seed, n = 120, low power.
- **Three seeds.** Run-level n = 3. The intervals are narrow because the system is close to deterministic, not because of large samples. Effects of about 1% are statistically detectable but not practically important. The pre-registered magnitude thresholds, not p-values, carry the conclusions.
- **Measurement limits.**
  - The KV gauge is polled every 0.25 s and can miss short peaks; the ledger bound brackets it from above.
  - nvidia-smi utilization is a kernel-active fraction, not occupancy.
  - Energy is board power integrated over the run.
- **max-model-len 4,096.** This bounds loop depth and document size (800 words; T16-D11). Longer contexts would raise the prefill share and could make layout and partition effects larger than measured here.
- **H2(b) = 0.497** is right at its 0.5 threshold. The "supported" verdict for diminishing returns at k = 8 should be read as marginal.
- **H3:** read the "inconclusive" verdict as a negative result on magnitude. The predicted ≥ 5% loop overhead does not exist at matched work.

## 6. Status

- **Complete within the approved scope:**
  - P1, B00 and the X01 T4 pilot;
  - B01–B04 (63/63, no trims);
  - B05 (its condition — pilot validation and quality gate — passed at G-E1.6-P1).
- **Serving configuration:** S-orig in place and preflight PASS at the end. No serving change was made at any point, so nothing needed restoring.
- **E1, E1.5 and E1.5s:** unchanged.
- **Not done, by scope:** multi-session contention, adaptive admission, multi-GPU, Bedrock and E2.
- **Git:** all work committed locally; nothing pushed.
