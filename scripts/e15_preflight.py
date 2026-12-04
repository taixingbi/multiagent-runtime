"""E1.5 preflight (authorization section 6). Reuses E1's P1 (idle + external occupants released) and P3 (scope:
endpoint is gpu-node-1, no cloud-provider SDK code); adds E1.5-specific checks.

  uv run python scripts/e15_preflight.py --mode S-obs [--live] [--offline]

P1 idle        0 running / 0 waiting over samples; every external occupant released (configs/gpu_external_occupancy.json)
P2 serving     exactly one `vllm serve` process; its args equal the expected E1.5 mode (src/e15/serving.py); vLLM
               version, model, dev mode; no other GPU compute process on the node
P3 scope       as E1 (scans src/ and scripts/ for cloud SDK names)
P4 manifests   every E1.5 manifest matches its frozen sha256 and regenerates byte-identically
P5 repo        tests pass, git clean, disk space
P6 lengths     (--live) worst E1.5 prompts + output fit max-model-len 4096; one real long request succeeds
Writes results/e1_5/preflight/<utc>.json.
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
import preflight as e1pf  # E1 preflight: read-only reuse of P1/P3 helpers

from e15 import serving

MAX_MODEL_LEN = 4096


def p2_serving(mode: str) -> dict:
    procs = [x for x in e1pf.node("ps -eo pid,args | grep -E '[p]ython[0-9.]* .*vllm serve'").splitlines() if x.strip()]
    pid, _, args = (procs[0].strip().partition(" ") if procs else ("", "", ""))
    args = args[args.find("vllm serve") + len("vllm serve"):].split() if "vllm serve" in args else []
    gpu_apps = [x for x in e1pf.node("nvidia-smi --query-compute-apps=pid --format=csv,noheader").split() if x.strip()]
    env = e1pf.node(f"tr '\\0' '\\n' < /proc/{pid}/environ | grep -E '^VLLM_SERVER_DEV_MODE=' || true").strip() if pid else ""
    ver = json.loads(e1pf.node("curl -s localhost:8000/version") or "{}").get("version")
    models = [m["id"] for m in json.loads(e1pf.node("curl -s localhost:8000/v1/models") or "{}").get("data", [])]
    m = e1pf.node("curl -s localhost:8000/metrics")
    cfg = next((x for x in m.splitlines() if x.startswith("vllm:cache_config_info{")), "")
    match = serving.matches(mode, args)
    ok = (len(procs) == 1 and match and ver == e1pf.VLLM_VERSION and e1pf.MODEL in models
          and env == "VLLM_SERVER_DEV_MODE=1" and len(gpu_apps) == 1 and 'enable_prefix_caching="True"' in cfg)
    return {"pass": ok, "pid": pid, "n_vllm_procs": len(procs), "gpu_compute_pids": gpu_apps, "expected_mode": mode,
            "detected_mode": serving.detect(args), "args_match": match, "version": ver, "models": models,
            "dev_mode": env, "cache_config_info": cfg[:300]}


def p4_manifests() -> dict:
    import e15_make_manifests as mk

    d = ROOT / "configs/e1_5"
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


def p5_repo(offline: bool) -> dict:
    r = e1pf.p5_repo(offline)
    return r


def p6_lengths() -> dict:
    from e1.client import VLLMClient
    from e1.prompts import build_messages
    from e1.telemetry import base_url_from_env
    from e15.driver import TaskFactory

    c = VLLMClient(base_url_from_env())
    fill = lambda n: " ".join(["value"] * n)
    try:
        worst = {}
        for wl, lay, words, out in (("WL-A", "P2", 2400, 64), ("WL-B", "P3", 2400, 64), ("WL-C", "P2", 1200, 256),
                                    ("WL-I", "P2", 2400, 64)):
            t = TaskFactory(wl, words, 99).get(0, "long")[-1]
            up = {"planner": fill(out), "executor": fill(out)}
            n = len(c.tokenize(build_messages(lay, "verifier", t, up)))
            worst[f"{wl}_{lay}_{words}w_out{out}"] = {"prompt": n, "fits": n + out <= MAX_MODEL_LEN}
        t = TaskFactory("WL-A", 2400, 98).get(0, "long")[0]
        g = c.chat(build_messages("P2", "verifier", t, {"planner": fill(64), "executor": fill(64)}), 64,
                   fixed_output=True)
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
        res["P2_serving"] = p2_serving(a.mode)
    res["P3_scope"] = e1pf.p3_scope()
    res["P4_manifests"] = p4_manifests()
    res["P5_repo"] = p5_repo(a.offline)
    if a.live:
        ok = all(v["pass"] for k, v in res.items() if k.startswith("P"))
        res["P6_lengths"] = p6_lengths() if ok else {"pass": False, "skipped": "P1-P5 not all passing"}
    res["pass"] = all(v["pass"] for k, v in res.items() if k.startswith("P"))
    print(json.dumps(res, indent=1))
    if not a.offline:
        out = ROOT / "results/e1_5/preflight"
        out.mkdir(parents=True, exist_ok=True)
        (out / f"{datetime.now(UTC).strftime('%Y-%m-%dT%H%M%S%z')}.json").write_text(json.dumps(res, indent=1))
    sys.exit(0 if res["pass"] else 1)


if __name__ == "__main__":
    main()
