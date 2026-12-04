"""Evaluation: the ONLY module that reads references (data/e1/references.jsonl). Workflow code never imports it.

Correctness: math = numeric exact match of the final answer; qa = SQuAD-style normalized EM and token F1.
Role adherence (format checks, no references needed):
  planner  : has >=1 numbered step, <=6 steps, no 'Final answer:' line
  executor : ends with a parsable 'Final answer:' line
  verifier : has 'Verdict: CORRECT|INCORRECT' and a 'Final answer:' line
"""

from __future__ import annotations

import json
import re
import string
from collections import Counter
from pathlib import Path

_FA = re.compile(r"final answer\s*:\s*(.+)", re.IGNORECASE)
_NUM = re.compile(r"-?\d[\d,]*(?:\.\d+)?")


def final_answer(text: str) -> str | None:
    m = _FA.findall(text or "")
    return m[-1].strip().strip("*").strip() if m else None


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
    t = text or ""
    steps = re.findall(r"^\s*\d+[.)]\s+\S", t, re.MULTILINE)
    fa = final_answer(t)
    if role == "planner":
        ok = 1 <= len(steps) <= 6 and fa is None
        return {"role_ok": ok, "n_steps": len(steps), "leaked_answer": fa is not None}
    if role == "executor":
        return {"role_ok": fa is not None, "has_final": fa is not None}
    v = re.search(r"verdict\s*:\s*\**\s*(correct|incorrect)", t, re.IGNORECASE)
    return {"role_ok": bool(v) and fa is not None, "verdict": v.group(1).upper() if v else None,
            "has_final": fa is not None}


def load_references(path: Path) -> dict[str, dict]:
    return {r["task_id"]: r for r in (json.loads(x) for x in path.read_text().splitlines() if x.strip())}
