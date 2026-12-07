"""Research review (2026-12-07): cross-experiment descriptive table, CPU only, no new runs.

  uv run python scripts/review_cross.py  -> results/review/cross_itl.json

Decode step time (ITL) against the mean number of running requests: E1.5 confirmatory closed-loop native runs at
the original pool (multi-workflow, mixed prefill and decode) vs E1.6 single-workflow fan-out executor phases
(decode only, `results/review/e16_extras.json`). Post hoc and exploratory: the workloads differ (E1.5 WL-A uses
64-token outputs and 600- or 2,400-word documents; E1.6 uses 256- or 1,024-token executor outputs and 800-word
documents), so this is a comparison of regimes, not a controlled contrast.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
rows = [json.loads(x) for x in (ROOT / "results/e1_5/tables/run_summary_confirm.jsonl").read_text().splitlines()]
g = defaultdict(list)
for r in rows:
    if (r.get("loop") == "closed" and r.get("policy") == "native" and r.get("pool_blocks") == 4662
            and not r.get("gap_s") and r.get("workload") == "WL-A"):
        g[(r["doc_words"], r["concurrency"])].append(r)


def mean(v, f):
    xs = [x[f] for x in v if x.get(f) is not None]
    return sum(xs) / len(xs) if xs else None


e15 = [{"doc_words": d, "concurrency": c, "n_runs": len(v), "running_mean": mean(v, "running_mean"),
        "itl_mean_ms": mean(v, "itl_mean_ms"), "decode_tok_s": mean(v, "decode_tok_s"),
        "wf_per_s": mean(v, "ss_wf_per_s"), "cached_frac": mean(v, "cached_frac"),
        "preemptions": mean(v, "preemptions")} for (d, c), v in sorted(g.items())]
ex = json.loads((ROOT / "results/review/e16_extras.json").read_text())["fanout"]
e16 = [{"point": p, "k": int(k), "step_ms": v["step_ms"]} for p, d in ex.items() for k, v in d["by_k"].items()]
out = {"note": "post hoc, exploratory; different workloads", "e15_wla_native_closed": e15, "e16_fanout_step": e16}
(ROOT / "results/review/cross_itl.json").write_text(json.dumps(out, indent=1) + "\n")
for r in e15:
    print({k: (round(v, 2) if isinstance(v, float) else v) for k, v in r.items()})
print(e16)
