# E1.5 Progress (Platform 3)

Times are ET. E1 is complete and frozen (tag `e1-single-gpu-pass`). This file tracks E1.5 only.

| Block | Status | Start (ET) | End (ET) | ETA → actual | CPU | GPU reserved | GPU measured | Requests valid / failed | Notes |
|---|---|---|---|---|---|---|---|---|---|
| B00 | PASS | 2026-12-04 18:10 | 2026-12-04 18:16 | 30–60 min → 6 min | same | 0 | 0 | 0 / 0 | 14 abstracts + vLLM docs + source verified; novelty boundary (MARS/Basin/Continuum prior art); protocol v1; plan rev 1 (GPU ≈19 h est.); KV events found (E15-D04); E1 single-wave confound (E15-D03) |
| B00-I | PASS | 2026-12-04 18:16 | 2026-12-04 18:26 | 1.5–2 h → 10 min | same | 0 | 0 | 0 / 0 | src/e15 + scripts/e15_*; 29 tests pass (13 new); mock end-to-end OK; KV-event decoder verified against vLLM 0.17.1 structs on node; manifests GT_orig (6), GT_obs (7), B01_pilot (24) frozen; decision timestamps corrected (guessed ahead of clock) |
| B01 · G-T | PASS | 2026-12-04 18:29 | 2026-12-04 19:00 | — → 31 min | same | yes | 29.0 min (16 runs) | 2,544 / 0 | GT_orig (6), GT_obs (7), GT_events (3); telemetry validated (E15-D12: subscriber binds); see telemetry_validation.md |
| B01 · pilot | PASS | 2026-12-04 19:01 | 2026-12-04 19:43 | — → 42 min | same | yes | 42.1 min (24 runs) | 4,872 / 0 | B01_confirm frozen (51 runs); B02 manifests frozen with cliff predictions (E15-D15) |
| B01 · confirm | PASS | 2026-12-04 19:44 | 2026-12-04 22:22 | ≈1.5 h → 2 h 38 min | same | yes | 106.4 min (51 runs) | 13,266 / 0 | 51/51 rc=0, 0 retries; KV events: 0 gaps / 0 missing / 0 unknown in all 51 runs. **Deviation:** repo moved ~/Documents → ~/Desktop mid-block; runner crashed after s306 (19:55, state.json path gone) with s306 output written to the old path. s306 (complete, rc=0) merged back unchanged; resumed 20:47 from s307. ≈52 min idle, GPU held on S-obs, no data lost |
| B02 | PASS | 2026-12-04 22:24 | 2026-12-05 01:15 | 3.5 h → 2 h 51 min | same | yes | 168.3 min (75 runs) | — / 0 | 75/75 rc=0; 3 restarts (S-cap-050 37,296 tok; S-cap-075 55,936; S-cap-hi 118,720 = 7,420 blocks); first preflight 22:23 failed on stale paths from the repo move (E15-D16), fixed. **H1 supported** (E15-D17): onsets 11 / 15–17 / 21 / 34 vs predicted 10.5 / 16 / 21 / 34; len600 60 vs 65 |
| B03 | PASS | 2026-12-05 01:18 | 2026-12-05 03:28 | 3 h → 2 h 10 min | same | yes | 130.0 min (72 runs) | — / 0 | 72/72; **H2 rejected as stated** (survival 1.000 at all delays/pressures; E15-D20); WL-I ≈ half WL-A throughput |
| B04 | PASS | 2026-12-05 03:28 | 2026-12-05 03:52 | 1.75 h → 24 min | same | yes | 24.0 min (30 runs) | — / 0 | 30/30; SLOs long 19.0 s / short 16.5 s; short class loses its advantage when mixed (decode batching, no evictions) |
| G-E1.5A | PASS | 2026-12-05 03:53 | 2026-12-05 04:05 | 30 min → 12 min | same | 0 | 0 | — | gate_e15a.md: 5 questions answered; H2a supported (AUC +0.158); B05 acceptance criteria + tuning grids frozen; deviation (policy drafted before B04 analysis) disclosed |
