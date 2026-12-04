"""Build the E1 real-task manifest (read-only from MultiAgentFailBench normalized data).

Writes data/e1/tasks.jsonl (agent-visible), data/e1/references.jsonl (evaluation only) — both git-ignored —
and configs/e1_task_manifest.json (ids + sha256 of the source files + selection rule; committed).
Selection: seeded random sample (seed 20261204) of GSM8K test and HotpotQA validation; HotpotQA limited to
inputs <= 6,000 characters so Planner+Executor+Verifier fit the 4,096-token context.
"""

import hashlib
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from e1.tasks import from_normalized  # noqa: E402

SRC = Path("/Users/h/Documents/paper/platform1-multiAgentFailBench/multiagentfailbench/data/normalized")
N = {"gsm8k": 60, "hotpotqa": 60}
SEED = 20261204


def main() -> None:
    out = Path("data/e1")
    out.mkdir(parents=True, exist_ok=True)
    tasks, refs, man = [], [], {"seed": SEED, "selection": "seeded sample; hotpotqa input <= 6000 chars", "sources": {}}
    for ds, n in N.items():
        tf, rf = SRC / ds / "tasks.jsonl", SRC / ds / "references.jsonl"
        rows = [json.loads(x) for x in tf.read_text().splitlines() if x.strip()]
        rmap = {r["reference_id"]: r for r in (json.loads(x) for x in rf.read_text().splitlines() if x.strip())}
        if ds == "hotpotqa":
            rows = [r for r in rows if len(r["input"]) <= 6000]
        pick = sorted(random.Random(SEED).sample(rows, n), key=lambda r: r["task_id"])
        for r in pick:
            tasks.append(from_normalized(r))
            refs.append({"task_id": r["task_id"], "domain": r["domain"], "answer": rmap[r["reference_id"]]["answer"]})
        man["sources"][ds] = {"tasks_sha256": hashlib.sha256(tf.read_bytes()).hexdigest(),
                              "references_sha256": hashlib.sha256(rf.read_bytes()).hexdigest(),
                              "revision": pick[0]["dataset_revision"], "task_ids": [r["task_id"] for r in pick]}
    (out / "tasks.jsonl").write_text("".join(json.dumps(t, sort_keys=True) + "\n" for t in tasks))
    (out / "references.jsonl").write_text("".join(json.dumps(t, sort_keys=True) + "\n" for t in refs))
    man["tasks_jsonl_sha256"] = hashlib.sha256((out / "tasks.jsonl").read_bytes()).hexdigest()
    Path("configs/e1_task_manifest.json").write_text(json.dumps(man, indent=1, sort_keys=True) + "\n")
    print(len(tasks), "tasks;", {d: len(v["task_ids"]) for d, v in man["sources"].items()})


if __name__ == "__main__":
    main()
