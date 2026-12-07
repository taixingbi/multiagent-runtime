"""E1.6 preflight (experimental_protocol.md 1). Reuses E1's P1/P3/P5 and E1.5's P2 (serving-mode args).

  uv run python scripts/e16_preflight.py --mode S-orig [--live] [--offline] [--samples 1]

P1 idle        0 running / 0 waiting; every external occupant released (configs/gpu_external_occupancy.json)
P2 serving     one `vllm serve`; args equal S-orig (src/e15/serving.py); one GPU compute process
P3 scope       no cloud-provider SDK code in src/ and scripts/
P4 manifests   every E1.6 manifest matches its frozen sha256 and regenerates byte-identically
P5 repo        tests pass, git clean, disk space
P6 lengths     (--live) every distinct manifest condition is replayed with a probe client that tokenizes each exact
               prompt on the server (outputs: fixed length, or 400 tokens in natural mode); every request's
               prompt + max_tokens must fit 4,096. One real request of the largest prompt is then sent.
Writes results/e1_6/preflight/<utc>.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
import e15_preflight as e15pf
import preflight as e1pf

from e15 import serving

MAX_MODEL_LEN = 4096
NATURAL_PROBE_OUT = 400  # > every E1 real-task output observed (max 315)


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


class Probe:
    """Client stand-in: tokenizes each prompt on the server, returns a dummy output of the requested length."""

    def __init__(self, real):
        self.real, self.worst, self.over = real, None, []

    def chat(self, messages, max_tokens, temperature=0.0, seed=0, fixed_output=False, response_format=None):
        from e1.client import Gen

        n = len(self.real.tokenize(messages))
        if self.worst is None or n + max_tokens > self.worst[0] + self.worst[1]:
            self.worst = (n, max_tokens, messages)
        if n + max_tokens > MAX_MODEL_LEN:
            self.over.append((n, max_tokens))
        k = max_tokens if fixed_output else NATURAL_PROBE_OUT
        t = time.time()
        return Gen(" value" * k, n, k, 0, t, t, t, "ok", "length")

    def reset_prefix_cache(self):
        return 0


def p6_lengths() -> dict:
    import e16_make_manifests as mk
    import e16_run as R

    from e1.client import VLLMClient
    from e1.telemetry import base_url_from_env
    from e16.topology import Ctx, Spec, Workflow

    c = VLLMClient(base_url_from_env())
    seen, rows, worst = set(), [], None
    try:
        for m in mk.manifests().values():
            for r in m["runs"]:
                key = json.dumps({k: v for k, v in r.items() if k not in ("name", "seed", "n_wf", "per_domain")},
                                 sort_keys=True)
                if key in seen:
                    continue
                seen.add(key)
                a = argparse.Namespace(tasks=r.get("tasks", "synthetic"), doc_words=r.get("doc_words", 1200),
                                       seed=r["seed"], n_wf=1, domain=None, per_domain=0)
                tasks = R.tasks_for(a)
                if a.tasks == "real":  # the task with the most document text
                    tasks = [max(tasks, key=lambda t: len(t.get("documents") or "") + len(t["question"]))]
                out = tuple(int(x) for x in r["out"].split(",")) if r.get("out") else None
                spec = Spec(r["topology"], r.get("k", 1), r.get("n", 1), r.get("mode", "decompose"),
                            r.get("context", "shared"), not r.get("unmatched", False), out)
                pr = Probe(c)
                with tempfile.TemporaryDirectory() as td:
                    Workflow(Ctx(pr, Path(td), r.get("layout", "P3")), spec, tasks[0], {}).run()
                rows.append({"condition": key, "max_prompt": pr.worst[0], "max_tokens": pr.worst[1],
                             "fits": not pr.over, "over": pr.over[:3]})
                if worst is None or pr.worst[0] + pr.worst[1] > worst[0] + worst[1]:
                    worst = pr.worst
        g = c.chat(worst[2], worst[1], fixed_output=True)
    finally:
        c.close()
    ok = all(x["fits"] for x in rows) and g.status == "ok"
    return {"pass": ok, "conditions": len(rows), "largest": {"prompt": worst[0], "max_tokens": worst[1]},
            "long_request_status": g.status, "long_request_error": g.error,
            "not_fitting": [x for x in rows if not x["fits"]], "rows": rows}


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
