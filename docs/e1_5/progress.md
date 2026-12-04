# E1.5 Progress (Platform 3)

Times are ET. E1 is complete and frozen (tag `e1-single-gpu-pass`). This file tracks E1.5 only.

| Block | Status | Start (ET) | End (ET) | ETA → actual | CPU | GPU reserved | GPU measured | Requests valid / failed | Notes |
|---|---|---|---|---|---|---|---|---|---|
| B00 | PASS | 2026-12-04 18:10 | 2026-12-04 18:16 | 30–60 min → 6 min | same | 0 | 0 | 0 / 0 | 14 abstracts + vLLM docs + source verified; novelty boundary (MARS/Basin/Continuum prior art); protocol v1; plan rev 1 (GPU ≈19 h est.); KV events found (E15-D04); E1 single-wave confound (E15-D03) |
| B00-I | PASS | 2026-12-04 18:16 | 2026-12-04 18:26 | 1.5–2 h → 10 min | same | 0 | 0 | 0 / 0 | src/e15 + scripts/e15_*; 29 tests pass (13 new); mock end-to-end OK; KV-event decoder verified against vLLM 0.17.1 structs on node; manifests GT_orig (6), GT_obs (7), B01_pilot (24) frozen; decision timestamps corrected (guessed ahead of clock) |
