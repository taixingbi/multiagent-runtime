"""Task manifests. Agent-visible fields only (question, documents, domain); references live in a
separate file read solely by e1.evaluate.

Sources (read-only):
  * real tasks: MultiAgentFailBench normalized GSM8K test (math) and HotpotQA validation (qa, documents =
    the 10 supplied paragraphs). Files are copied by scripts/build_manifest.py into data/e1/ (git-ignored);
    only ids + sha256 go into the committed manifest.
  * synthetic documents (performance microbenchmarks only): deterministic pseudo-text of a controlled token
    length; questions about them are not scored.
"""

from __future__ import annotations

import json
import random
from pathlib import Path

WORDS = ["system", "cache", "block", "token", "agent", "memory", "planner", "executor", "verifier", "request", "prefix", "model", "latency", "queue", "river", "mountain", "harbor", "engine", "signal", "record", "ledger", "archive", "channel", "bridge", "market", "garden", "lantern", "meadow", "crystal", "compass", "orbit", "vector", "matrix", "kernel", "thread", "socket", "buffer", "packet", "frame", "window", "sensor", "station", "copper", "silver", "amber", "violet", "indigo", "scarlet", "maple", "cedar", "willow", "birch", "falcon", "heron", "otter", "badger", "lynx"]


def synthetic_document(n_words: int, seed: int, title: str = "") -> str:
    rnd = random.Random(seed)
    sents, cur = [], []
    for _ in range(n_words):
        cur.append(rnd.choice(WORDS))
        if len(cur) >= rnd.randint(8, 16):
            sents.append(" ".join(cur).capitalize() + ".")
            cur = []
    if cur:
        sents.append(" ".join(cur).capitalize() + ".")
    return (f"{title}\n" if title else "") + " ".join(sents)


def synthetic_task(doc_words: int, seed: int, n_docs: int = 1, doc_seeds: list[int] | None = None) -> dict:
    seeds = doc_seeds or [seed * 1000 + i for i in range(n_docs)]
    docs = "\n\n".join(
        f"[{i + 1}] " + synthetic_document(doc_words // len(seeds), s, f"Document {s}") for i, s in enumerate(seeds)
    )
    return {"task_id": f"syn_{seed}_{doc_words}_{'-'.join(map(str, seeds))}", "domain": "doc", "documents": docs,
            "question": f"Which colour words appear most often in the documents? (request {seed})", "synthetic": True}


def from_normalized(row: dict) -> dict:
    """Convert a MultiAgentFailBench normalized task row to an agent-visible E1 task."""
    inp = row["input"]
    if row["domain"] == "qa" and "\n\nContext:\n" in inp:
        q, ctx = inp.split("\n\nContext:\n", 1)
        return {"task_id": row["task_id"], "domain": "qa", "question": q.replace("Question: ", "", 1).strip(),
                "documents": ctx.strip(), "synthetic": False}
    return {"task_id": row["task_id"], "domain": row["domain"], "question": inp.strip(), "documents": "",
            "synthetic": False}


def load_tasks(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


def synthetic_w5(n_tasks: int, total_words: int, shared_fraction: float, seed: int, n_docs: int = 4) -> list[dict]:
    """W5: each task has n_docs documents; round(shared_fraction*n_docs) come from one common pool, in the same
    order and first (so the overlap is a token prefix), the rest are unique to the task."""
    k = round(shared_fraction * n_docs)
    common = [900_000 + seed * 100 + i for i in range(k)]
    out = []
    for t in range(n_tasks):
        own = [seed * 100_000 + t * 10 + i for i in range(n_docs - k)]
        task = synthetic_task(total_words, seed * 10_000 + t, doc_seeds=common + own)
        task["shared_fraction"] = shared_fraction
        out.append(task)
    return out
