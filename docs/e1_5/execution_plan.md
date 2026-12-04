# E1.5 Execution Plan (rev 1, 2026-12-04, end of B00)

Platform 3, experiment E1.5: the KV cache capacity cliff. Governing documents:

- instruction: `approvals/execution/e1_5_authorization.md`
- protocol: `docs/e1_5/protocol.md`
- literature: `docs/e1_5/literature_review.md`
- decisions: `docs/e1_5/decisions.md`
- progress: `docs/e1_5/progress.md`
- machine state: `results/e1_5/state.json`

## Namespaces (E1 remains read-only)

| What | E1.5 location |
|---|---|
| code | `src/e15/` (imports `e1` modules; never edits them), `scripts/e15_*.py` |
| manifests | `configs/e1_5/{pilot,confirm}/`, `configs/e1_5/manifest_index.json` |
| raw data | `results/e1_5/raw/{pilot,confirm,diag}/<run>/`; mock runs in `results/e1_5/_mock/`, never indexed |
| tables and figures | `results/e1_5/tables/`, `results/e1_5/figures/` |
| docs | `docs/e1_5/` |
| tracking | `results/e1_5/block_tracking.jsonl` (UTC and ET), `results/e1_5/run_index.jsonl` |

## Blocks, order and estimates

GPU estimates come from E1's measured rates: WL-A 0.41–0.84 workflows/s; sustained runs of N = max(48, 3c) workflows; about 15 s overhead per run. Each restart takes ≈3 min.

| Block | Content | Runs (approx.) | CPU | GPU (est.) |
|---|---|---|---|---|
| B00 | literature, protocol, plan | — | 25 min | 0 |
| B00-I | implementation: sustained and open-loop driver, per-chunk ITL, KV-event subscriber, admission-policy interface, observation filters, slot-class mixing, WL-I; mock tests; manifest generator; preflight extension | — | ≈1.5–2 h | 0 |
| B01 | preflight → restart to S-obs → **telemetry validation (G-T)** → pilot sweep (WL-A c ∈ {8, 12, 16, 18, 20, 22, 24, 28, 32}; WL-B and WL-C on 5 points each; plus E1-style single wave) → freeze → confirmatory (3 workloads × 5 points × 3 runs) | ≈20 diagnostic + 20 pilot + 45 confirmatory | 15 min | ≈3 h |
| B02 | capacity 0.5×, 0.75× and 1.5× (3 restarts) × 5 points × 3 runs; input length {600, 1,200, 2,400} × 2 points × 3; output 256 × 3 points × 3 | ≈70 | 20 min | ≈3.5 h |
| B03 | delays {0, 0.5, 1, 2, 5, 10} s × pressure {low, med, high} × 3; WL-I matched × 3 pressures × 2 delays × 3 | ≈72 | 20 min | ≈3 h |
| B04 | WL-M composition {25, 50, 75}% short × load {16, 24} × 3; isolated class baselines × 3 | ≈48 | 20 min | ≈1.75 h |
| G-E1.5A | characterization review; acceptance criteria frozen; scheduler design | — | 30 min | 0 |
| B05 | 6 policies × {WL-A open loop, WL-M} × 3 seeds, after tuning on pilot seeds | ≈36 + ≈20 tuning | 30 min | ≈4.5 h |
| B06 | 3 observability modes × 2 workloads × 3, plus 2 ablations × 2 × 3 | ≈30 | 20 min | ≈3 h |
| R | restore the original command and verify | — | — | ≈0.25 h |
| B07 | statistics, figures, final report, gate | — | ≈1.5 h | 0 |

**Total estimate:** GPU ≈ 19 h; CPU ≈ 5.5 h. Starting B00-I at about 18:30 ET on 2026-12-04, with continuous execution and no external occupancy, the finish is **about 14:00–16:00 ET on 2026-12-05**. The ETA is revised after the B01 pilot measures the real rates. Sizes may be cut, but never below 3 runs per confirmatory condition. Any cut is logged as a decision and reported.

## Execution order and server restarts

S-orig check → S-obs (B01, B03, B04, B05, B06; B02's 1× points) → S-cap-0.5× → S-cap-0.75× → S-cap-1.5× (B02) → back to S-obs → … → S-orig restore.

To minimise restarts, B02's capacity arms run as one contiguous segment after B01.

## GPU ownership rules (each GPU block)

- Preflight runs `--live` before every block and after every restart: node idle (0 running and 0 waiting requests), no GPU process other than our single vLLM, every occupant in `configs/gpu_external_occupancy.json` released, and the serving mode matching the manifest.
- If ownership is uncertain, E1.5 stops (authorization §6).
- Never gpu-node-2, no AWS or Bedrock, no vLLM source changes, no driver, OS or network changes.

## Reporting

After every block: status, ET start and end, ETA vs actual, CPU time, GPU reservation, GPU measured time, idle/diagnostic/discarded time, valid and failed requests, findings, artifacts, deviations, remaining blocks with ETA. All of this goes in `docs/e1_5/progress.md` and `results/e1_5/state.json`, so work can resume after a context reset.
