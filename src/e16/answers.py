"""Final-answer rule for E1.6 natural-regime workflows (quality protocol, T16-D10). Never reads gold answers.

Reconstructs a workflow's outputs from request_manifest rows (node -> output_text) and applies MAFB's rule
(e1.roles.final_answer: accept -> candidate, revise -> verifier answer, reject -> no answer) generalised to
several candidates:

  last verdict = the last verifier node (T1: verifier; T2: verifier; T3/T4: verifier_it<n>)
  candidates   = the executor outputs the last verifier saw (T1/T3: one; T2/T4: k)
  accept       : one candidate -> its answer; k candidates -> the verdict's own "answer" if non-empty, else the
                 most frequent normalised candidate answer (ties -> lowest branch index)
  revise       : the verdict's answer
  reject       : no answer ("rejected")
  unparsable verdict -> no answer ("invalid_output")
"""

from __future__ import annotations

import re
from collections import Counter

from e1 import roles

_NUM = re.compile(r"-?\d[\d,]*(?:\.\d+)?")


def _key(ans: str) -> str:
    m = _NUM.search(ans or "")
    return m.group(0).replace(",", "") if m and len(ans.strip()) <= 20 else " ".join((ans or "").lower().split())


def last_round(nodes: dict[str, str]) -> tuple[str | None, list[str]]:
    """(verdict text, candidate texts in branch order) of the workflow's final round."""
    vers = sorted((n for n in nodes if n.startswith("verifier")), key=lambda n: int(n.split("it")[1]) if "it" in n else 0)
    if not vers:
        return None, []
    last = vers[-1]
    it = last.split("_it")[1] if "_it" in last else None
    if it is None:  # T1 / T2
        ex = sorted((n for n in nodes if n == "executor" or re.fullmatch(r"executor_\d+", n)),
                    key=lambda n: int(n.split("_")[1]) if "_" in n else 0)
    else:  # T3: executor_it<n>; T4: executor_it<n>_<i>
        ex = sorted((n for n in nodes if n == f"executor_it{it}" or n.startswith(f"executor_it{it}_")),
                    key=lambda n: int(n.rsplit("_", 1)[1]) if n.count("_") == 2 else 0)
    return nodes[last], [nodes[n] for n in ex]


def final_answer(nodes: dict[str, str]) -> tuple[str | None, str]:
    ver, cands = last_round(nodes)
    if ver is None or not cands:
        return None, "invalid_output"
    if len(cands) == 1:
        return roles.final_answer({"executor": cands[0], "verifier": ver})
    v, err = roles.parse("verifier", ver)
    if err:
        return None, "invalid_output"
    if v["decision"] == "reject":
        return None, "rejected"
    if v["decision"] == "revise" or (v.get("answer") or "").strip():
        return v["answer"], "completed"
    answers = []
    for c in cands:
        cv, cerr = roles.parse("executor", c)
        if not cerr and (cv["answer"] or "").strip():
            answers.append(cv["answer"])
    if not answers:
        return None, "invalid_output"
    counts = Counter(_key(a) for a in answers)
    best = max(counts.values())
    return next(a for a in answers if counts[_key(a)] == best), "completed"
