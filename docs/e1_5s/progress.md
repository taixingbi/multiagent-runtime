# E1.5s Progress

| Block | Status | Start (ET) | End (ET) | GPU | Notes |
|---|---|---|---|---|---|
| P0 | DONE, approved 16:59 | 2026-12-05 ≈15:05 | 2026-12-05 15:30 | none | evidence review, literature (11 papers), protocol drafts; GPU idle on S-orig |
| B00-I | DONE | 2026-12-05 16:59 | 2026-12-05 17:19 | none | instrumentation, tests, manifests; G-T2 CPU part (E16-D08) |
| B00 | DONE (36/36 OK) | 2026-12-05 17:20 | 2026-12-05 19:01 | gpu-node-1, S-obs | λ0 = 1.1 (fallback rule), SLOs, matched rates, G-T2 live PASS (E16-D09) |
| B01-cal | DONE (34/34 OK) | 2026-12-05 19:03 | 2026-12-05 21:50 | gpu-node-1, S-obs | C1 L=20, C2 B=50,192, C1b 2,000 ms (edge selection, E16-D11) |
| Rename E1.6 → E1.5s | DONE | 2026-12-05 20:13 | 2026-12-05 21:52 | none | docs 20:13–20:17; code/configs/results at the block boundary 21:50–21:52 (E16-D10, D12) |
| B01-orc | DONE (60/60 OK) | 2026-12-05 21:53 | 2026-12-06 03:03 | gpu-node-1, S-obs | 60 runs: 15 workloads × O1 budgets {25,096, 37,644, 50,192, 75,288}, seed 821 |
| B01 | DONE (237/237 OK) | 2026-12-06 03:05 | 2026-12-07 00:03 | gpu-node-1, S-obs | 237 confirmatory runs, seeds 831–833 (E16-D13) |
| G-E1.5s-P1 | REPORT WRITTEN, reviewed | 2026-12-07 00:03 | 2026-12-07 00:07 | none (S-obs idle) | H1 supported narrowly (EQ-P after Holm); B02 full/core (E16-D14); P2 not started |
| P2 | DEFERRED by owner (2026-12-07) | — | — | none | not started; no partial results. W0 grid extension not run |
| R (restore S-orig) | DONE | 2026-12-07 07:20 | 2026-12-07 07:31 | gpu-node-1 | stop S-obs, relaunch original command; preflight S-orig PASS P1–P6, args_match |
