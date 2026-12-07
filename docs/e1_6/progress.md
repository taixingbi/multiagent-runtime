# E1.6 Progress

| Block | Status | Start (ET) | End (ET) | GPU | Notes |
|---|---|---|---|---|---|
| E1.5s close-out | DONE | 2026-12-07 07:20 | 2026-12-07 07:32 | gpu-node-1: stop S-obs, restore S-orig | E16-D15; preflight S-orig PASS P1–P6 |
| P0 | DONE, approved 08:31 | 2026-12-07 07:32 | 07:45 | none | design, literature, topology code + 17 mock tests, pilot design |
| B00-I | DONE | 2026-12-07 08:31 | 2026-12-07 08:43 | none (live tokenizer for P6 only) | T4 + tests; run_block, preflight (P6 length replay), segment (no restart), manifests B00 (19) + X01 (6); metrics, cost model, quality protocol, B00 gate script; docs 1,200 → 800 words (T16-D11); 69 tests |
| B00 | DONE (19/19 OK) | 2026-12-07 08:43:57 | 2026-12-07 09:19:58 | gpu-node-1, S-orig, 36 min | gate PASS (9/9 checks); rules E_heavy 1024, E_loop 256, k8 kept; B05 quality gate PASS |
| X01 (explore) | DONE (6/6 OK) | 2026-12-07 09:20:29 | 2026-12-07 09:38:18 | gpu-node-1, S-orig, 18 min | T4 ≈ T2 × T3 composition within 1–2% |
| B01 | DONE (15/15) | 2026-12-07 09:40:35 | 11:25:44 | gpu-node-1, S-orig, 1.75 h | H1 supported (T2k4 0.391); H3 inconclusive (1.006 / 1.012 < 1.05) |
| B02 | DONE (15/15) | 11:26:23 | 12:05:55 | gpu-node-1, S-orig, 0.66 h | H2 supported (a 0.213, b 0.497 marginal) |
| B03 | DONE (18/18) | 12:06:39 | 13:49:45 | gpu-node-1, S-orig, 1.72 h | H5 supported (+0.40 / +0.30 cached); loop cost = added demand |
| B04 | DONE (15/15) | 13:50:23 | 15:16:40 | gpu-node-1, S-orig, 1.44 h | H6 supported on margin (partition 1.056, P0 1.047) |
| B05 | DONE (3/3; 1 rule retry) | 15:17:17 | 16:16:30 | gpu-node-1, S-orig, 0.99 h | quality gate PASS; accuracy 73.3 / 75.0 / 70.0%, n.s. |
| Analysis + reports | DONE | 16:17 | 16:21 | final preflight S-orig PASS 16:18 | `final_report.md`; H4 supported (KV peak 0.060) |
