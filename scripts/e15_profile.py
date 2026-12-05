"""Application history profile for app/white modes (protocol 9): expected prompt tokens per stage, per class, taken
from EARLIER runs' request ledgers (never from the run that uses it). Max over runs of the per-stage p95, so the
estimate is conservative.

  uv run python scripts/e15_profile.py OUT.json long=GLOB [short=GLOB ...]
e.g. long='results/e1_5/raw/confirm/B01c_WLA_c*' short='results/e1_5/raw/pilot/B01p_iso_WLM_short*'
"""
import glob
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STAGES = ("planner", "executor", "verifier")


def p95(xs):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(0.95 * len(xs)))]


out, src = {}, {}
for arg in sys.argv[2:]:
    cls, pat = arg.split("=", 1)
    per = {s: [] for s in STAGES}
    runs = sorted(glob.glob(str(ROOT / pat)))
    for r in runs:
        for line in (Path(r) / "request_ledger.jsonl").read_text().splitlines():
            q = json.loads(line)
            if q.get("cls", cls) == cls and q.get("status") == "ok":
                per[q["role"]].append(q["input_tokens"])
    out[cls] = [p95(per[s]) for s in STAGES]
    src[cls] = {"runs": [Path(r).name for r in runs], "n_requests": {s: len(per[s]) for s in STAGES}}
Path(sys.argv[1]).write_text(json.dumps({**out, "_source": src}, indent=1) + "\n")
print(json.dumps(out))
