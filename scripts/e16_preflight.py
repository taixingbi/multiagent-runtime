"""E1.6 preflight (experimental_protocol.md section 1). Reuses E1's P1/P3/P5 and E1.5's P2 (serving-mode args).

  uv run python scripts/e16_preflight.py --mode S-obs [--live] [--offline] [--samples 1]

P1 idle        0 running / 0 waiting; every external occupant released (configs/gpu_external_occupancy.json)
P2 serving     one `vllm serve`; args equal the expected mode (src/e15/serving.py); version, model, dev mode; one
               GPU compute process
P3 scope       no cloud-provider SDK code in src/ and scripts/
P4 manifests   every E1.6 manifest matches its frozen sha256 and regenerates byte-identically
P5 repo        tests pass, git clean, disk space
P6 lengths     (--live) the largest E1.6 verifier prompt + cap of every shape fits 4,096; one real long request succeeds
Writes results/e1_6/preflight/<utc>.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
import e15_preflight as e15pf  # noqa: E402  (P2 serving check)
import preflight as e1pf  # noqa: E402

from e15 import serving  # noqa: E402

MAX_MODEL_LEN = 4096


def p4_manifests() -> dict:
    import e16_make_manifests as mk

    d = ROOT / "configs/e1_6"
    p = d / "manifest_index.json"
    if not p.exists():
        return {"pass": False, "error": "no manifest index"}
    idx = json.loads(p.read_text())
    bad = [f for f, v in idx["files"].items() if hashlib.sha256((d / f).read_bytes()).hexdigest() != v["sha256"]]
    gen = mk.manifests()
    drift = [f for f in idx["files"] if f.removesuffix(".json") in gen
             and mk.dump(gen[f.removesuffix(".json")]) != (d / f).read_text()]
    return {"pass": not bad and not drift, "sha_mismatch": bad, "regeneration_drift": drift,
            "manifests": len(idx["files"]), "runs": sum(v["runs"] for v in idx["files"].values())}


def p6_lengths() -> dict:
    from e1.client import VLLMClient
    from e1.telemetry import base_url_from_env
    from e16 import workload as W
    from e16.driver import stage_messages

    c = VLLMClient(base_url_from_env())
    worst = {}
    try:
        for name, sh in W.SHAPES.items():
            wf = W.trace(W.stationary(name, 1.0, 100), 99)[0]
            wf = {**wf, "cls": "long", "doc_words": sh.doc_words, "out": sh.out}
            tk = W.tasks_for(99, wf)
            up = {"planner": " ".join(["value"] * sh.out), "executor": " ".join(["value"] * sh.out)}
            n = len(c.tokenize(stage_messages(wf, tk, 2, {} if wf["independent"] else up, "x")))
            worst[name] = {"prompt": n, "cap": sh.out, "fits": n + sh.out <= MAX_MODEL_LEN}
        wf = W.trace(W.stationary("IN-L", 1.0, 100), 98)[0]
        g = c.chat(stage_messages(wf, W.tasks_for(98, wf), 2, {"planner": "value " * 64, "executor": "value " * 64},
                                  "x"), 64, fixed_output=True)
    finally:
        c.close()
    ok = all(v["fits"] for v in worst.values()) and g.status == "ok"
    return {"pass": ok, "worst": worst, "long_request_status": g.status, "long_request_error": g.error}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", required=True, choices=list(serving.MODES))
    ap.add_argument("--samples", type=int, default=3)
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--offline", action="store_true")
    a = ap.parse_args()
    os.chdir(ROOT)
    res: dict = {"utc": datetime.now(UTC).isoformat(timespec="seconds"), "mode": a.mode}
    if not a.offline:
        res["P1_idle"] = e1pf.p1_idle(a.samples)
        res["P2_serving"] = e15pf.p2_serving(a.mode)
    res["P3_scope"] = e1pf.p3_scope()
    res["P4_manifests"] = p4_manifests()
    res["P5_repo"] = e1pf.p5_repo(a.offline)
    if a.live:
        ok = all(v["pass"] for k, v in res.items() if k.startswith("P"))
        res["P6_lengths"] = p6_lengths() if ok else {"pass": False, "skipped": "P1-P5 not all passing"}
    res["pass"] = all(v["pass"] for k, v in res.items() if k.startswith("P"))
    print(json.dumps(res, indent=1))
    if not a.offline:
        out = ROOT / "results/e1_6/preflight"
        out.mkdir(parents=True, exist_ok=True)
        (out / f"{datetime.now(UTC).strftime('%Y-%m-%dT%H%M%S%z')}.json").write_text(json.dumps(res, indent=1))
    sys.exit(0 if res["pass"] else 1)


if __name__ == "__main__":
    main()
