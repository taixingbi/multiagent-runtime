"""Generate the frozen E1 GPU experiment manifests (configs/e1_experiments/*.json + manifest_index.json).

Deterministic: rerunning produces byte-identical files. Each manifest lists finite runs of scripts/run.py (or
scripts/microbench.py) with the serving mode they require. Execution order minimises restarts:

  phase A (original server, APC on):  B02_apc, B05, B06_apc, B07_pilot
  phase B (restart with APC off):     B02_noapc, B04, B06_noapc
  restore original command

Sizing (revise after B02 measures real throughput):
  perf runs   : synthetic tasks, --fixed-output 64, concurrency 1, 3 repetitions (distinct seeds), 12 workflows
  correctness : real tasks (60 GSM8K + 60 HotpotQA), JSON-schema outputs, concurrency 8, 1 repetition
B07 main matrix is frozen only after the pilot (authorization section 13): B07_main.json is written later.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "configs/e1_experiments"
REPS = (1, 2, 3)
PERF = {"tasks": "synthetic", "fixed_output": 64, "limit": 12, "concurrency": 1, "doc_words": 1200}
REAL = {"tasks": "real", "concurrency": 8}


def run(name: str, **kw) -> dict:
    return {"name": name, "script": "run.py", **kw}


def perf(prefix: str, wl: str, layout: str, **kw) -> list[dict]:
    return [run(f"{prefix}_{wl}_{layout}_syn_r{r}", workload=wl, layout=layout, seed=r, reset=True, **(PERF | kw))
            for r in REPS]


def manifests() -> dict[str, dict]:
    m: dict[str, dict] = {}
    m["B02_apc"] = {"block": "B02", "server": "apc", "runs": [
        {"name": "B02_micro_apc", "script": "microbench.py", "phase": "apc", "reps": 5, "out_tokens": 32}]}
    m["B02_noapc"] = {"block": "B02", "server": "noapc", "runs": [
        {"name": "B02_micro_noapc", "script": "microbench.py", "phase": "noapc", "reps": 5, "out_tokens": 32}]}

    b04 = perf("B04_noapc", "W2", "P0") + perf("B04_noapc", "W1", "P0")
    b04.append(run("B04_noapc_W2_P0_real", workload="W2", layout="P0", seed=0, **REAL))
    m["B04"] = {"block": "B04", "server": "noapc", "runs": b04}

    b05 = perf("B05_apc_cold", "W2", "P0") + perf("B05_apc_cold", "W1", "P0") + perf("B05_apc_cold", "W3", "P0", k=3)
    b05 += [run(f"B05_apc_warm_W2_P0_syn_r{r}", workload="W2", layout="P0", seed=r, reset=True, warm=True, **PERF)
            for r in REPS]
    for words in (300, 600, 2400):  # shared-context length sweep (1200 is the PERF default above)
        b05 += perf(f"B05_apc_cold_len{words}", "W2", "P0", **(PERF | {"doc_words": words}))
    b05.append(run("B05_apc_W2_P0_real", workload="W2", layout="P0", seed=0, reset=True, **REAL))
    m["B05"] = {"block": "B05", "server": "apc", "runs": b05}

    b06a, b06n = [], []
    for lay in ("P1", "P2", "P3"):
        b06a += perf("B06_apc", "W2", lay)
        b06a.append(run(f"B06_apc_W2_{lay}_real", workload="W2", layout=lay, seed=0, reset=True, **REAL))
        b06n += perf("B06_noapc", "W2", lay)
    b06a += perf("B06_apc", "W3", "P2", k=3) + perf("B06_apc", "W6", "P3", k=3)
    m["B06_apc"] = {"block": "B06", "server": "apc", "runs": b06a}
    m["B06_noapc"] = {"block": "B06", "server": "noapc", "runs": b06n}

    pilot = []
    for c in (1, 4, 16):
        pilot.append(run(f"B07p_W4_P2_c{c}", workload="W4", layout="P2", seed=11, reset=True,
                         **(PERF | {"concurrency": c, "limit": 32})))
    for f in (0.0, 0.5, 0.9):
        pilot.append(run(f"B07p_W5_P2_c8_f{int(f * 100)}", workload="W5", layout="P2", seed=12, reset=True,
                         shared_fraction=f, **(PERF | {"concurrency": 8, "limit": 32})))
    for g in (0.0, 1.0, 5.0):
        pilot.append(run(f"B07p_W5_P3_c8_f50_gap{g:g}", workload="W5", layout="P3", seed=13, reset=True,
                         shared_fraction=0.5, gap=g, **(PERF | {"concurrency": 8, "limit": 32})))
    pilot.append(run("B07p_W4_P2_c16_long", workload="W4", layout="P2", seed=14, reset=True,
                     **(PERF | {"concurrency": 16, "limit": 32, "doc_words": 2400})))
    m["B07_pilot"] = {"block": "B07", "server": "apc", "runs": pilot,
                      "note": "pilot only; B07_main.json is frozen from pilot results"}
    m["B07_main"] = {"block": "B07", "server": "apc", "runs": b07_main(),
                     "note": "frozen 2026-12-04 from the B07 pilot (E-D13); 3 repetitions per configuration"}
    return m


def b07_main() -> list[dict]:
    """Frozen from the pilot (E-D13). The pilot never exceeded 76% KV use, lost no reuse and saw 0 preemptions, so
    the main matrix extends the working set beyond the 74,592-token pool and combines delays with pressure."""
    base = PERF | {"limit": 32}
    runs = []
    for r in (21, 22, 23):
        for c in (1, 4, 8, 16):  # A: concurrency curve, low -> moderate pressure
            runs.append(run(f"B07m_A_W4_P2_c{c}_r{r}", workload="W4", layout="P2", seed=r, reset=True,
                            **(base | {"concurrency": c})))
        for c in (16, 24, 32):  # B: high pressure, long prompts (working set beyond the pool at c >= 24)
            runs.append(run(f"B07m_B_W4_P2_long_c{c}_r{r}", workload="W4", layout="P2", seed=r, reset=True,
                            **(base | {"concurrency": c, "doc_words": 2400})))
        for f in (0.0, 0.25, 0.5, 0.75, 0.9):  # C: shared-document fraction across workflows
            runs.append(run(f"B07m_C_W5_P2_c8_f{int(f * 100)}_r{r}", workload="W5", layout="P2", seed=r,
                            reset=True, shared_fraction=f, **(base | {"concurrency": 8})))
        for g in (0.0, 0.5, 2.0, 5.0):  # D: dependency delay under pressure
            runs.append(run(f"B07m_D_W5_P3_long_c24_f50_gap{g:g}_r{r}", workload="W5", layout="P3", seed=r,
                            reset=True, shared_fraction=0.5, gap=g,
                            **(base | {"concurrency": 24, "doc_words": 2400, "limit": 48})))
        runs.append(run(f"B07m_E_W4_P2_mix300-2400_c16_r{r}", workload="W4", layout="P2", seed=r, reset=True,
                        doc_words_mix="300,2400", **(base | {"concurrency": 16})))  # E: mixed short/long
        runs.append(run(f"B07m_F_W4_P2_burst16_gap5_r{r}", workload="W4", layout="P2", seed=r, reset=True,
                        burst=16, burst_gap=5.0, **base))  # F: bursty arrivals
    return runs


ORDER = ["B02_apc", "B05", "B06_apc", "B07_pilot", "B07_main", "B02_noapc", "B04", "B06_noapc"]


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    idx = {"order": ORDER, "files": {}}
    ms = manifests()
    assert set(ms) == set(ORDER)
    for k in ORDER:
        names = [r["name"] for r in ms[k]["runs"]]
        assert len(names) == len(set(names)), k
        body = json.dumps(ms[k], indent=1, sort_keys=True) + "\n"
        (OUT / f"{k}.json").write_text(body)
        idx["files"][f"{k}.json"] = {"sha256": hashlib.sha256(body.encode()).hexdigest(), "runs": len(names),
                                     "server": ms[k]["server"]}
    all_names = [r["name"] for k in ORDER for r in ms[k]["runs"]]
    assert len(all_names) == len(set(all_names)), "run names must be globally unique"
    (OUT / "manifest_index.json").write_text(json.dumps(idx, indent=1, sort_keys=True) + "\n")
    print(json.dumps({k: v["runs"] for k, v in idx["files"].items()}))


if __name__ == "__main__":
    main()
