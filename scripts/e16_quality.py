"""E1.6 quality evaluation (natural regime; quality protocol T16-D10). Runs locally only: gold answers never go to
the GPU node. Final answers follow src/e16/answers.py; scoring is E1's unchanged evaluator (math numeric EM, QA
SQuAD EM / F1); adherence per role is E1's.

  uv run python scripts/e16_quality.py RUN_DIR [RUN_DIR ...]  -> JSON per run (and per-workflow rows on --rows)
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from e1.evaluate import adherence, load_references, score
from e16.answers import final_answer

GOLD = ROOT / "data/e1/references.jsonl"


def evaluate_run(run: Path, gold: dict | None = None) -> dict:
    gold = gold or load_references(GOLD)
    led = {r["request_id"]: r for r in map(json.loads, (run / "request_ledger.jsonl").read_text().splitlines())}
    wf_nodes: dict[str, dict[str, str]] = defaultdict(dict)
    wf_task: dict[str, str] = {}
    adh = defaultdict(list)
    for m in map(json.loads, (run / "request_manifest.jsonl").read_text().splitlines()):
        r = led[m["request_id"]]
        wf_nodes[m["workflow_id"]][m["node"]] = m["output_text"]
        wf_task[m["workflow_id"]] = r["task_id"]
        adh[r["role"]].append(adherence(r["role"], m["output_text"]))
    rows = []
    for wid, nodes in wf_nodes.items():
        g = gold[wf_task[wid]]
        ans, term = final_answer(nodes)
        rows.append({"workflow_id": wid, "task_id": wf_task[wid], "domain": g["domain"], "answer": ans,
                     "termination": term, **score(g["domain"], ans, g["answer"])})
    by = defaultdict(list)
    for r in rows:
        by[r["domain"]].append(r["correct"])
    n = len(rows)
    return {"run": run.name, "n": n, "accuracy": sum(r["correct"] for r in rows) / n if n else None,
            "by_domain": {d: {"n": len(v), "accuracy": sum(v) / len(v)} for d, v in by.items()},
            "termination": {t: sum(r["termination"] == t for r in rows) for t in {r["termination"] for r in rows}},
            "extractable": sum(r["termination"] != "invalid_output" for r in rows) / n if n else None,
            "adherence": {role: {"n": len(v), "parsed": sum(x["parsed"] for x in v) / len(v),
                                 "json_only": sum(x["json_only"] for x in v) / len(v),
                                 "role_ok": sum(x["role_ok"] for x in v) / len(v)} for role, v in adh.items()},
            "rows": rows}


if __name__ == "__main__":
    show_rows = "--rows" in sys.argv
    for p in [a for a in sys.argv[1:] if not a.startswith("--")]:
        res = evaluate_run(Path(p))
        if not show_rows:
            res.pop("rows")
        print(json.dumps(res, indent=1))
