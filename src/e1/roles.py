"""MultiAgentFailBench v1 Planner/Executor/Verifier, reused for E1 (decision E-D05).

The role templates, answer formats and JSON output contracts are vendored, unmodified, from
MultiAgentFailBench (see vendor/mafb_v1/PROVENANCE.json for commit and sha256 pins). E1 does not import
MultiAgentFailBench. This module ports the small pieces of its agent logic that E1 needs:

  system_prompt   AgentSpec.system_prompt: template with <<ANSWER_FORMAT>> filled per domain
  render_upstream AgentSpec.build_context: "UPSTREAM <TYPE> FROM <ROLE>:\n" + canonical JSON of the parsed view
  parse           _extract_json_object + the output model's field defaults (pydantic-free)
  final_answer    chain._final_answer with reject_policy "no_answer"

E1 deviation (E-D06): the Verifier sees the plan as well as the candidate, in every layout, because the
append-only layout P3 necessarily contains the plan and the layouts must carry the same information.
"""

from __future__ import annotations

import json
import re
from functools import cache
from importlib import resources

ROLES = ("planner", "executor", "verifier")
OUTPUT_TYPE = {"planner": "plan", "executor": "candidate", "verifier": "verdict"}
# Upstream visibility per role (E-D06: verifier also sees the plan).
VISIBLE = {"planner": (), "executor": ("planner",), "verifier": ("planner", "executor")}
ANSWER_FORMAT_SLOT = "<<ANSWER_FORMAT>>"
# E1 synthetic "doc" tasks use the qa answer format (short span); MAFB has no "doc" domain.
DOMAIN_FORMAT = {"math": "math", "qa": "qa", "doc": "qa"}
# Field order and defaults of MAFB PlanContent / CandidateContent / VerdictContent (kind excluded).
FIELDS = {
    "plan": {"facts": [], "assumptions": [], "subtasks": []},
    "candidate": {"reasoning": "", "intermediate": [], "answer": None},
    "verdict": {"rationale": "", "decision": None, "answer": None},
}
_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL)
_VENDOR = "e1.vendor.mafb_v1"


def _read(name: str) -> str:
    return resources.files(_VENDOR).joinpath(name).read_text(encoding="utf-8")


@cache
def template(role: str) -> str:
    return _read(f"{role}_v1.txt")


@cache
def answer_formats() -> dict[str, str]:
    return json.loads(_read("answer_formats_v1.json"))


@cache
def contracts() -> dict:
    return json.loads(_read("contracts.json"))


def system_prompt(role: str, domain: str) -> str:
    t = template(role)
    if ANSWER_FORMAT_SLOT not in t:
        return t
    return t.replace(ANSWER_FORMAT_SLOT, answer_formats()[DOMAIN_FORMAT[domain]])


def response_format(role: str) -> dict:
    """OpenAI-style json_schema response_format, exactly as MAFB's AgentSpec.response_format() returns it."""
    return contracts()[role]["response_format"]


def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def extract_json_object(text: str) -> dict | None:
    m = _FENCE_RE.match(text or "")
    candidate = m.group(1) if m else (text or "").strip()
    for attempt in (candidate, candidate[candidate.find("{") : candidate.rfind("}") + 1]):
        if not attempt:
            continue
        try:
            obj = json.loads(attempt)
        except ValueError:
            continue
        if isinstance(obj, dict):
            return obj
    return None


def parse(role: str, text: str) -> tuple[dict | None, str | None]:
    """(view, failure_reason). view has exactly the contract fields, defaults filled, like MAFB's model_dump."""
    obj = extract_json_object(text)
    if obj is None:
        return None, "no_json_object"
    kind = OUTPUT_TYPE[role]
    view = {k: obj.get(k, d) for k, d in FIELDS[kind].items()}
    if kind == "candidate" and not isinstance(view["answer"], str):
        return None, "schema_violation"
    if kind == "verdict":
        if view["decision"] not in ("accept", "reject", "revise"):
            return None, "schema_violation"
        if view["decision"] == "revise" and view["answer"] is None:
            return None, "schema_violation"
    if kind == "plan" and not all(isinstance(view[k], list) for k in FIELDS["plan"]):
        return None, "schema_violation"
    return view, None


def render_upstream(role: str, text: str) -> str:
    """One upstream block in MAFB's format. Unparsable output is passed on verbatim (MAFB would stop the
    workflow; E1 keeps the workload shape fixed and scores the failure separately)."""
    view, _ = parse(role, text)
    body = canonical_json(view) if view is not None else text
    return f"UPSTREAM {OUTPUT_TYPE[role].upper()} FROM {role.upper()}:\n{body}"


def upstream_blocks(role: str, outputs: dict[str, str | list[str]]) -> list[str]:
    """Blocks visible to `role`. A list value (W6: k executor candidates) renders one block per item."""
    blocks = []
    for r in VISIBLE[role]:
        v = outputs.get(r)
        if v is not None:
            blocks += [render_upstream(r, x) for x in (v if isinstance(v, list) else [v])]
    return blocks


def as_text(v: str | list[str]) -> str:
    """Raw output(s) as one assistant turn (P3)."""
    return v if isinstance(v, str) else "\n\n".join(v)


def final_answer(outputs: dict[str, str]) -> tuple[str | None, str]:
    """(answer, termination) from a W2 workflow's raw outputs, MAFB rule with reject_policy=no_answer."""
    if "verifier" in outputs:
        v, err = parse("verifier", outputs["verifier"])
        if err:
            return None, "invalid_output"
        if v["decision"] == "revise":
            return v["answer"], "completed"
        if v["decision"] == "reject":
            return None, "rejected"
    if "executor" not in outputs:
        return None, "invalid_output"
    c, err = parse("executor", outputs["executor"])
    if err:
        return None, "invalid_output"
    return c["answer"], "completed"
