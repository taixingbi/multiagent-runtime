# E1 B06: Shared-Prefix Organisation (prompt layout × APC)

Status: **complete.** APC-on arms ran 2026-12-04 14:00–14:19 ET; no-cache arms ran 15:35–15:44 ET on the restarted no-cache server; both on gpu-node-1 against localhost. Analysed in B09 (`results/e1/tables/b09_layout_apc_factorial.json`, `b09_real_layouts.json`; figures 12, 12b and 13).

Layouts (`src/e1/prompts.py`):

- **P0**: MAFB-native; the role template in the system message, then task and documents.
- **P1**: shared-first; documents, then role.
- **P2**: explicit sections; a shared section, then a role section.
- **P3**: an append-only transcript; each agent extends the previous prompt and its output.

Factorial: 4 layouts × APC on/off on W2 synthetic (1,200-word documents, 64 fixed output tokens, 3 runs each). P0's no-cache arm is B04 and its APC arm is B05. The real-task arm has 120 tasks, with APC on.

## Performance (W2 synthetic, mean of 3 runs)

| Layout | Input tok/request | Cached fraction (APC on) | TTFT p50 off → on (ms) | Workflow latency p50 off → on (ms) | Workflow gain from APC [95% CI] |
|---|---|---|---|---|---|
| P0 | 1,844 | 0.111 | 406 → 350 | 5,010 → 4,863 | −147 ms [−161, −134] (−2.9%) |
| P1 | 1,895 | 0.577 | 408 → 145 | 5,034 → 4,392 | −641 ms [−652, −630] (−12.7%) |
| P2 | 1,908 | 0.588 | 409 → 111 | 5,035 → 4,384 | −651 ms [−656, −643] (−12.9%) |
| P3 | 2,086 | 0.647 | 443 → 96 | 5,174 → 4,339 | −835 ms [−840, −832] (−16.1%) |

Workflow throughput gain from APC: P0 +2.7%, P1 +14.6%, P2 +15.0%, P3 +18.9%.

**Interaction, measured in both directions:**

- **With APC off, the reordered layouts are slightly slower than P0.** Workflow latency is +24 ms for P1 [12, 37], +25 for P2 [17, 39] and +164 for P3 [156, 178], because their prompts are longer: P3 carries the transcript.
- **With APC on, they are faster:** −470, −478 and −524 ms respectively.

The layout change only pays off with prefix caching, and caching only pays off with the layout change. Neither alone recovers the shared documents.

**Ceiling.** Even P3 with 65% reuse removes only 16% of workflow time. Decode (3 × 64 tokens ≈ 3.8 s at 50 tokens/s) is unchanged by any layout. The remaining 4.3 s is ≈88% decode.

## Correctness (120 real tasks, APC on, task-paired against P0)

| Layout | Accuracy | Math / QA | vs P0 [95% CI] | McNemar fixes / breaks, p | Verifier broke a correct answer |
|---|---|---|---|---|---|
| P0 | 0.667 | 0.733 / 0.600 | | | 8 |
| P1 | 0.633 | 0.750 / 0.517 | −0.033 [−0.125, +0.058] | 13 / 17, p = 0.58 | 8 |
| P2 | 0.650 | 0.800 / 0.500 | −0.017 [−0.100, +0.075] | 13 / 15, p = 0.85 | 2 |
| P3 | 0.733 | 0.850 / 0.617 | +0.067 [−0.025, +0.158] | 19 / 11, p = 0.20 | 1 |

**No layout's accuracy differs significantly from P0's** at n = 120, so the reorderings are performance-safe. P3 points upward: the verifier broke 1 correct answer under P3 against 8 under P0. Detecting a 7-point difference at this discordance rate would need about 3–4× more tasks. This is recorded as a hypothesis, not a finding. JSON-only adherence is 1.0 under every layout; the role contract is kept in 100% of cases, except under P2, where it is 99.2% (one workflow). On real tasks, the cached fraction with APC is 0.219 for P0, 0.472 for P1, 0.508 for P2 and 0.642 for P3; real outputs vary in length, so these sit below the synthetic values.

## Other workloads (APC on)

- W3 fan-out with P2: cached fraction 0.600. Placing the shared section first recovers the fan-out reuse that P0 lost (0.116 in B05).
- W6 with P3: cached fraction 0.776.

## Recommendation for Platform 3

Put shared context before role-specific content (P2), or use an append-only transcript (P3) when downstream agents need upstream output anyway. Neither change costs accuracy here, and each recovers 5–6× more prefix reuse than the original layout.
