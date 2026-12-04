"""Evaluation: the ONLY module that reads references (data/e1/references.jsonl). Workflow code never imports it.

Agents follow the MultiAgentFailBench v1 JSON contracts (e1.roles). The workflow's final answer follows MAFB:
accept -> candidate answer, revise -> verifier answer, reject -> no answer.
Correctness: math = numeric exact match; qa = SQuAD-style normalized EM and token F1; doc (synthetic) unscored.
Role adherence (no references needed):
  json_only : the response is exactly one JSON object (MAFB contract: no text before or after it)
  parsed    : the object satisfies the role's output contract
  planner   : >= 1 subtask and no "answer" key (does not solve the task)
  executor  : non-empty "answer"
  verifier  : decision in accept/revise/reject (revise carries an answer)
Verifier effect (B06 semantic validation): kept_correct / fixed / broke / kept_wrong / rejected_*.
"""

from __future__ import annotations

import json
import re
import string
from collections import Counter
from pathlib import Path

from e1 import roles

_NUM = re.compile(r"-?\d[\d,]*(?:\.\d+)?")


def final_answer(outputs: dict) -> tuple[str | None, str]:
    """(answer, termination) of a workflow from its raw role outputs."""
    return roles.final_answer(outputs)


def _num(s: str | None) -> float | None:
    if not s:
        return None
    m = _NUM.findall(s.replace("$", ""))
    if not m:
        return None
    try:
        return float(m[-1].replace(",", ""))
    except ValueError:
        return None


def _norm(s: str) -> str:
    s = s.lower()
    s = "".join(ch for ch in s if ch not in set(string.punctuation))
    s = re.sub(r"\b(a|an|the)\b", " ", s)
    return " ".join(s.split())


def f1(pred: str, gold: str) -> float:
    p, g = _norm(pred).split(), _norm(gold).split()
    common = Counter(p) & Counter(g)
    k = sum(common.values())
    if not p or not g or k == 0:
        return float(p == g)
    pr, rc = k / len(p), k / len(g)
    return 2 * pr * rc / (pr + rc)


def score(domain: str, answer: str | None, gold: str) -> dict:
    if answer is None:
        return {"correct": False, "em": 0.0, "f1": 0.0, "parsed": False}
    if domain == "math":
        a, g = _num(answer), _num(gold)
        ok = a is not None and g is not None and abs(a - g) < 1e-6
        return {"correct": ok, "em": float(ok), "f1": float(ok), "parsed": a is not None}
    em = float(_norm(answer) == _norm(gold))
    return {"correct": bool(em), "em": em, "f1": f1(answer, gold), "parsed": True}


def adherence(role: str, text: str) -> dict:
    t = (text or "").strip()
    view, err = roles.parse(role, t)
    out = {"json_only": t.startswith("{") and t.endswith("}"), "parsed": view is not None, "parse_error": err}
    if view is None:
        return out | {"role_ok": False}
    if role == "planner":
        obj = roles.extract_json_object(t) or {}
        leaked = "answer" in obj
        return out | {"role_ok": bool(view["subtasks"]) and not leaked, "n_subtasks": len(view["subtasks"]),
                      "leaked_answer": leaked}
    if role == "executor":
        return out | {"role_ok": bool(view["answer"].strip())}
    return out | {"role_ok": True, "decision": view["decision"]}


def verifier_effect(candidate_correct: bool, final_correct: bool, decision: str | None) -> str:
    """How verification changed the outcome relative to the executor's candidate."""
    if decision == "reject":
        return "rejected_correct" if candidate_correct else "rejected_wrong"
    if candidate_correct:
        return "kept_correct" if final_correct else "broke"
    return "fixed" if final_correct else "kept_wrong"


def load_references(path: Path) -> dict[str, dict]:
    return {r["task_id"]: r for r in (json.loads(x) for x in path.read_text().splitlines() if x.strip())}
