"""E1 GPU preflight. Every check must PASS before any E1 GPU request (plan revision 2).

  uv run python scripts/preflight.py [--mode apc|noapc] [--samples 3] [--live] [--offline]

  P1 node released  every external occupant in configs/gpu_external_occupancy.json released (marker + no local
                    process); node-1 running == waiting == 0 for N samples 20 s apart
  P2 serving        node-1 process args == recorded original (apc) or E1 restart (noapc); vLLM 0.17.1;
                    Qwen/Qwen2.5-7B-Instruct served; VLLM_SERVER_DEV_MODE=1; prefix caching == --mode
  P3 scope          endpoint host is gpu-node-1 (never gpu-node-2); no AWS/Bedrock code in src/ or scripts/
  P4 manifests      every manifest's sha256 == manifest_index.json, and regeneration is byte-identical
  P5 repo/tests     pytest passes; git tree clean; >= 5 GiB free locally and on node-1
  P6 lengths (--live, after P1-P5 pass) worst-case prompts fit max_model_len; one long-prompt request with
                    max_tokens 768 is accepted (vLLM clamps max_tokens to the remaining context)

--offline runs only P3-P5 (no node-1 contact). Writes results/e1/preflight/<utc>.json (not for --offline).
Exit 0 only if every executed check passes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
NODE = "gpu-node-1"
MODEL = "Qwen/Qwen2.5-7B-Instruct"
VLLM_VERSION = "0.17.1"
MAX_MODEL_LEN = 4096


def sh(cmd: list[str], timeout: int = 60) -> tuple[int, str]:
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    return p.returncode, p.stdout + p.stderr


def node(cmd: str, timeout: int = 60) -> str:
    rc, out = sh(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", NODE, cmd], timeout)
    if rc != 0:
        raise RuntimeError(f"ssh {NODE} failed: {out[-300:]}")
    return out


def metric_sum(text: str, name: str) -> float:
    return sum(float(x.split()[-1]) for x in text.splitlines() if x.startswith((name + "{", name + " ")))


# Node availability: configs/gpu_external_occupancy.json describes any external workload temporarily occupying
# node-1 (a resource constraint only). Each occupant is released when its marker file contains the release text
# and none of its local processes remain.
OCC = json.loads((ROOT / "configs/gpu_external_occupancy.json").read_text())


def occupants_released() -> tuple[bool, list[dict]]:
    status = []
    for o in OCC["occupants"]:
        m = o["released_when_file_contains"]
        p = Path(m["path"])
        txt = p.read_text() if p.exists() else ""
        _, out = sh(["pgrep", "-fl", o["local_process_pattern"]])
        procs = [x for x in out.splitlines() if x.strip() and "preflight" not in x and "pgrep" not in x]
        status.append({"occupant": o["label"], "marker_released": m["text"] in txt,
                       "marker_failed": o.get("blocking_failed_marker", "\0") in txt, "local_processes": len(procs)})
    return all(x["marker_released"] and not x["local_processes"] for x in status), status


def p1_idle(samples: int) -> dict:
    released, occ = occupants_released()
    seen = []
    for i in range(samples):
        m = node("curl -s localhost:8000/metrics")
        seen.append((metric_sum(m, "vllm:num_requests_running"), metric_sum(m, "vllm:num_requests_waiting")))
        if i + 1 < samples:
            time.sleep(20)
    ok = released and all(r == 0 and w == 0 for r, w in seen)
    return {"pass": ok, "external_occupants": occ, "running_waiting_samples": seen}


def p2_serving(mode: str) -> dict:
    st = json.loads((ROOT / "results/e1/state.json").read_text())
    orig = st["original_serving"]["command"]
    want = orig if mode == "apc" else orig.replace("--enable-prefix-caching", "--no-enable-prefix-caching")
    ps = node("ps -eo pid,args | grep -E '[p]ython[0-9.]* .*vllm serve' | head -1").strip()
    pid, _, args = ps.partition(" ")
    args = args[args.find("vllm serve"):] if "vllm serve" in args else args
    env = node(f"tr '\\0' '\\n' < /proc/{pid}/environ | grep -E '^VLLM_SERVER_DEV_MODE=' || true").strip()
    ver = json.loads(node("curl -s localhost:8000/version") or "{}").get("version")
    models = [m["id"] for m in json.loads(node("curl -s localhost:8000/v1/models") or "{}").get("data", [])]
    m = node("curl -s localhost:8000/metrics")
    cfg = next((x for x in m.splitlines() if x.startswith("vllm:cache_config_info{")), "")
    apc = 'enable_prefix_caching="True"' in cfg
    # the noapc start may append no other args; compare normalised token sets for the expected command
    same_args = args.split() == want.split() if mode == "apc" else set(want.split()) <= set(args.split())
    ok = same_args and ver == VLLM_VERSION and MODEL in models and env == "VLLM_SERVER_DEV_MODE=1" and (
        apc == (mode == "apc"))
    return {"pass": ok, "pid": pid, "args_match": same_args, "version": ver, "models": models, "dev_mode": env,
            "prefix_caching": apc, "expected_mode": mode}


def p3_scope() -> dict:
    from e1.telemetry import base_url_from_env

    host = urlparse(base_url_from_env()).hostname or ""
    _, out = sh(["ssh", "-G", NODE])
    node_host = next((ln.split()[1] for ln in out.splitlines() if ln.startswith("hostname ")), NODE)
    _, out2 = sh(["ssh", "-G", "gpu-node-2"])
    node2_host = next((ln.split()[1] for ln in out2.splitlines() if ln.startswith("hostname ")), "gpu-node-2")
    pat = re.compile(r"\b(boto3|botocore|bedrock|amazonaws)\b", re.IGNORECASE)
    hits = [str(p.relative_to(ROOT)) for d in ("src", "scripts") for p in (ROOT / d).rglob("*.py")
            if p.name != "preflight.py" and pat.search(p.read_text())]
    ok = host in (NODE, node_host) and host not in ("gpu-node-2", node2_host) and not hits
    return {"pass": ok, "endpoint_is_node1": host in (NODE, node_host), "aws_code_hits": hits}


def p4_manifests() -> dict:
    import make_experiments as mk

    exp = ROOT / "configs/e1_experiments"
    idx = json.loads((exp / "manifest_index.json").read_text())
    bad = [f for f, v in idx["files"].items() if hashlib.sha256((exp / f).read_bytes()).hexdigest() != v["sha256"]]
    gen = mk.manifests()
    drift = [k for k in idx["order"] if json.dumps(gen[k], indent=1, sort_keys=True) + "\n" != (exp / f"{k}.json").read_text()]
    return {"pass": not bad and not drift, "sha_mismatch": bad, "regeneration_drift": drift,
            "runs": sum(v["runs"] for v in idx["files"].values())}


def p5_repo(offline: bool) -> dict:
    rc, out = sh(["uv", "run", "pytest", "-q"], timeout=300)
    tests = rc == 0
    rc, st = sh(["git", "-C", str(ROOT), "status", "--porcelain"])
    clean = rc == 0 and not st.strip()
    free_local = shutil.disk_usage(ROOT).free / 2**30
    free_node = None
    if not offline:
        free_node = int(node("df -k --output=avail ~ | tail -1").strip()) / 2**20
    ok = tests and clean and free_local > 5 and (free_node is None or free_node > 5)
    return {"pass": ok, "tests": out.strip().splitlines()[-1] if out.strip() else "", "git_clean": clean,
            "free_gib_local": round(free_local, 1), "free_gib_node1": None if free_node is None else round(free_node, 1)}


def p6_lengths() -> dict:
    from e1.client import VLLMClient
    from e1.prompts import build_messages
    from e1.tasks import load_tasks, synthetic_task
    from e1.telemetry import base_url_from_env

    c = VLLMClient(base_url_from_env())
    try:
        fill = " ".join(["value"] * 64)
        syn = synthetic_task(2400, 99)
        worst_syn = max(len(c.tokenize(build_messages(lay, "verifier", syn, {"planner": fill, "executor": fill})))
                        for lay in ("P0", "P1", "P2", "P3"))
        real = max(load_tasks(ROOT / "data/e1/tasks.jsonl"), key=lambda t: len(t["question"]) + len(t["documents"]))
        worst_real_in = max(len(c.tokenize(build_messages(lay, "executor", real, {}))) for lay in ("P0", "P3"))
        long_prompt = build_messages("P3", "verifier", real, {"planner": fill * 6, "executor": fill * 6})
        n_long = len(c.tokenize(long_prompt))
        g = c.chat(long_prompt, 768, temperature=0.0)
    finally:
        c.close()
    ok = worst_syn + 64 <= MAX_MODEL_LEN and worst_real_in < MAX_MODEL_LEN - 768 and g.status == "ok"
    return {"pass": ok, "worst_synthetic_prompt_tokens": worst_syn, "worst_real_executor_prompt_tokens": worst_real_in,
            "long_prompt_tokens": n_long, "long_request_status": g.status, "long_request_error": g.error,
            "long_request_completion_tokens": g.completion_tokens}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="apc", choices=["apc", "noapc"])
    ap.add_argument("--samples", type=int, default=3)
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--offline", action="store_true")
    a = ap.parse_args()
    os.chdir(ROOT)
    res: dict = {"utc": datetime.now(UTC).isoformat(timespec="seconds"), "mode": a.mode}
    if not a.offline:
        res["P1_idle"] = p1_idle(a.samples)
        res["P2_serving"] = p2_serving(a.mode)
    res["P3_scope"] = p3_scope()
    res["P4_manifests"] = p4_manifests()
    res["P5_repo"] = p5_repo(a.offline)
    if a.live:
        if all(v["pass"] for k, v in res.items() if k.startswith("P")):
            res["P6_lengths"] = p6_lengths()
        else:
            res["P6_lengths"] = {"pass": False, "skipped": "P1-P5 not all passing; no GPU request sent"}
    res["pass"] = all(v["pass"] for k, v in res.items() if k.startswith("P"))
    print(json.dumps(res, indent=1))
    if not a.offline:
        out = ROOT / "results/e1/preflight"
        out.mkdir(parents=True, exist_ok=True)
        (out / f"{res['utc'].replace(':', '')}.json").write_text(json.dumps(res, indent=1) + "\n")
    sys.exit(0 if res["pass"] else 1)


if __name__ == "__main__":
    main()
