"""H2a: does workflow dependency information predict parent-prefix eviction beyond request-level information?

Unit: a dependent request (executor or verifier) in confirmatory closed-loop runs where evictions occur (any run with
at least one evicted and one intact dependent prefix). Label: the parent's shared prefix was evicted before the
child's first token (tier D, event x ledger join). Two logistic models, evaluated by leave-one-run-out AUC:
  R (request-level): child input tokens, in-flight requests at submission, run concurrency, time since run start
  R+W (adds workflow information): stage (verifier vs executor), parent-to-child gap, parent's age at child
      submission, the parent's shared-prefix length in blocks
H2a is rejected if AUC(R+W) - AUC(R) < 0.05 (protocol 1).
  uv run python scripts/e15_h2a.py
"""
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from e15_analyze import jl, parent_eviction_join  # noqa: E402

R_FEATS = ["input_tokens", "inflight", "concurrency", "t_rel"]
W_FEATS = ["is_verifier", "gap", "parent_age", "shared_blocks"]


def rows_for(run: Path) -> list[dict]:
    det: list = []
    parent_eviction_join(run, det)
    if not det or len({d["outcome"] == "intact" for d in det}) < 2:
        return []
    led = {r["request_id"]: r for r in jl(run / "request_ledger.jsonl")}
    meta = json.loads((run / "meta.json").read_text())
    t0 = meta["t0"]
    c = json.loads(meta["args"]).get("concurrency") if isinstance(meta["args"], str) else meta["args"].get("concurrency")
    spans = sorted((r["t_start"], r["t_end"]) for r in led.values())
    out = []
    for d in det:
        ch, pa = led[d["rid"]], led[d["parent"]]
        cs = ch["t_start"]
        out.append({"run": run.name, "y": int(d["outcome"] != "intact"), "input_tokens": ch["input_tokens"],
                    "inflight": sum(1 for a, b in spans if a <= cs < b), "concurrency": c, "t_rel": cs - t0,
                    "is_verifier": int(ch["role"] == "verifier"), "gap": cs - pa["t_end"],
                    "parent_age": cs - pa["t_start"], "shared_blocks": d["shared_blocks"]})
    return out


def fit(X, y, l2=1e-2, iters=50):
    w = np.zeros(X.shape[1])
    for _ in range(iters):  # Newton / IRLS
        p = 1 / (1 + np.exp(-X @ w))
        g = X.T @ (p - y) + l2 * w
        H = (X.T * (p * (1 - p))) @ X + l2 * np.eye(len(w))
        w -= np.linalg.solve(H, g)
    return w


def auc(s, y):
    order = np.argsort(s)
    ranks = np.empty(len(s))
    ranks[order] = np.arange(1, len(s) + 1)
    for v in np.unique(s):  # average ties
        m = s == v
        ranks[m] = ranks[m].mean()
    n1 = y.sum()
    n0 = len(y) - n1
    return (ranks[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0)


def loro_auc(data, feats):
    runs = sorted({d["run"] for d in data})
    s, ys = [], []
    for r in runs:
        tr = [d for d in data if d["run"] != r]
        te = [d for d in data if d["run"] == r]
        Xtr = np.array([[d[f] for f in feats] for d in tr], float)
        mu, sd = Xtr.mean(0), Xtr.std(0) + 1e-9
        Xtr = np.c_[np.ones(len(tr)), (Xtr - mu) / sd]
        w = fit(Xtr, np.array([d["y"] for d in tr], float))
        Xte = np.c_[np.ones(len(te)), (np.array([[d[f] for f in feats] for d in te], float) - mu) / sd]
        s += list(Xte @ w)
        ys += [d["y"] for d in te]
    return auc(np.array(s), np.array(ys))


def main():
    runs = sorted(p for p in (ROOT / "results/e1_5/raw/confirm").iterdir() if (p / "meta.json").exists()
                  and "wave" not in p.name and not p.name.startswith(("B03_WLI", "B04_iso")))
    data = [x for r in runs for x in rows_for(r)]
    used = sorted({d["run"] for d in data})
    a_r, a_rw = loro_auc(data, R_FEATS), loro_auc(data, R_FEATS + W_FEATS)
    res = {"runs_used": len(used), "requests": len(data), "evicted": sum(d["y"] for d in data),
           "auc_request": round(float(a_r), 4), "auc_request_plus_workflow": round(float(a_rw), 4), "gain": round(float(a_rw - a_r), 4),
           "h2a_supported": bool(a_rw - a_r >= 0.05), "runs": used}
    (ROOT / "results/e1_5/tables/h2a.json").write_text(json.dumps(res, indent=1) + "\n")
    print(json.dumps({k: v for k, v in res.items() if k != "runs"}))



def ablation():
    """R + one workflow feature at a time (which dependency signal carries the gain)."""
    runs = sorted(p for p in (ROOT / "results/e1_5/raw/confirm").iterdir() if (p / "meta.json").exists()
                  and "wave" not in p.name and not p.name.startswith(("B03_WLI", "B04_iso")))
    data = [x for r in runs for x in rows_for(r)]
    base = loro_auc(data, R_FEATS)
    out = {f: round(float(loro_auc(data, R_FEATS + [f]) - base), 4) for f in W_FEATS}
    p = ROOT / "results/e1_5/tables/h2a.json"
    res = json.loads(p.read_text())
    res["ablation_gain_single_feature"] = out
    p.write_text(json.dumps(res, indent=1) + "\n")
    print(out)


if __name__ == "__main__":
    main()
    ablation()
