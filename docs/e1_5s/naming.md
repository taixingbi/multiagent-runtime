# E1.5s naming (formerly E1.6)

**Owner instruction, 2026-12-05 ≈20:13 ET:** rename the phase E1.6 → **E1.5s**, a supplementary study of E1.5 (token-budget generalization under dynamic workload shift), not a separate major phase. Administrative only. Scope, experimental matrix, hypotheses, statistics, frozen parameters and approval gates are unchanged, and no run is repeated.

## Labels

| Old | New |
|---|---|
| E1.6 | E1.5s |
| G-E1.6-P0 / -P1 / -P2 / -Final | G-E1.5s-P0 / -P1 / -P2 / -Final |
| commit prefix `E1.6:` | `E1.5s:` (commits before the rename keep `E1.6`) |

## Paths

| Old | New | When |
|---|---|---|
| `docs/e1_6/` | `docs/e1_5s/` | done 20:13–20:17 ET, while B01-cal ran (docs are not read by the runner) |
| `src/e16/` (package `e16`) | `src/e15s/` (package `e15s`) | done 21:50–21:52 ET at the B01-cal → B01-orc boundary |
| `scripts/e16_*.py`, `scripts/e16_segment.sh` | `scripts/e15s_*.py`, `scripts/e15s_segment.sh` | done 21:50–21:52 ET |
| `tests/test_e16.py` | `tests/test_e15s.py` | done 21:50–21:52 ET |
| `configs/e1_6/` | `configs/e1_5s/` (manifest bytes and sha256 unchanged) | done 21:50–21:52 ET |
| `results/e1_6/` (raw, tables, tracking, preflight) | `results/e1_5s/` (file bytes unchanged; moved with `git mv`) | done 21:50–21:52 ET |

The code, config and results moves wait for a block boundary because `run_block` rsyncs `src/`, `scripts/` and `configs/` to the GPU node, and it writes to `results/` during a block. Git history follows every file through `git mv` (`git log --follow`).

## Identifiers kept unchanged (reproducibility / resumability)

| Identifier | Why kept |
|---|---|
| Decision IDs `E16-D01` … | cited in commit messages of the history (e.g. 90d23b2 cites E16-D08) |
| Run names (`B00_…`, `B01cal_…`, later `B01orc_…`, `B01_…`) and manifest keys (`B00`, `B01_cal`, …) | contain no phase label; they key tracking, resume and raw directories |
| Manifest contents and sha256 in `manifest_index.json` | frozen; only the directory moves |
| Raw files' internal fields (`meta.json` paths, `E1_GIT` commit ids) | recorded data; not rewritten |
| Trace RNG `Random(seed*7919+16)` | changing the constant would change every trace (trace_sha) |
| Seeds (801–862) | frozen |
| Node runner dir `~/e16_runner/` on gpu-node-1 | infrastructure path; renaming would only create a second copy on the node |
| Memory note slug `e16-approval` | internal; content updated to E1.5s |

Old commit messages (d83bfe3 … dec3191 and the B01-cal completion commit) keep the `E1.6` prefix; history is not rewritten.

## Name reuse: the new E1.6 (2026-12-07)

On 2026-12-07 the owner started a **new** phase named E1.6: single-GPU, single-session multi-agent workflow topology characterization (`docs/e1_6/`). It is **not** this study. Commits up to and including 31bb640 whose message starts with `E1.6:`, and decision IDs `E16-D01`–`E16-D15`, belong to E1.5s. The new E1.6 uses decision IDs `T16-Dxx`, commit prefix `E1.6 (topology):`, and node runner directory `~/e16topo_runner/`. Old history under `docs/e1_6/`, `src/e16/` and similar paths, before commit a79385a, is E1.5s material.
