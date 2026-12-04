"""Prompt layouts P0-P3 for the Planner -> Executor -> Verifier workflow.

All layouts carry the same information to each role; only ordering and message structure differ.
Role instructions are identical text in every layout (ROLE_INSTR); the common workflow instruction is
COMMON. Nothing here ever sees reference answers.

P0  original, role-first: system = role instruction + common; user = task/documents + upstream outputs.
P1  shared-first: system = common; user = task/documents, then role instruction + upstream outputs.
P2  explicit sections: system = common; user = [shared documents][shared task][shared workflow state]
    then [agent-private instructions][agent-private input].
P3  workflow-aware append-only transcript: system = common; user = task/documents; each agent's output
    becomes an assistant turn and the next agent's instruction a new user turn, so every request's
    message list extends the previous request's list (prefix-preserving across dependent requests).
"""

from __future__ import annotations

LAYOUTS = ("P0", "P1", "P2", "P3")
ROLES = ("planner", "executor", "verifier")

COMMON = (
    "You are one agent in a three-stage workflow: a Planner writes a short plan, an Executor follows the "
    "plan to solve the task, and a Verifier checks the Executor's solution. Use only the information "
    "provided. Be concise."
)

ROLE_INSTR = {
    "planner": (
        "Role: Planner. Write a numbered plan of at most 4 short steps for solving the task. "
        "Do not solve the task and do not state a final answer."
    ),
    "executor": (
        "Role: Executor. Follow the plan to solve the task. Show brief work, then end with a line of the "
        "form 'Final answer: <answer>'."
    ),
    "verifier": (
        "Role: Verifier. Check the Executor's solution against the task and the provided information. "
        "Reply with 'Verdict: CORRECT' or 'Verdict: INCORRECT', one sentence of justification, then a line "
        "'Final answer: <answer>' giving the answer you believe is correct."
    ),
}

DOMAIN_HINT = {
    "math": "The answer is a single number.",
    "qa": "The answer is a short span (a few words) or yes/no.",
    "doc": "The answer is a short span from the documents.",
}


def _shared(task: dict) -> str:
    """Task text plus documents: the common context every role receives."""
    docs = task.get("documents") or ""
    q = task["question"]
    hint = DOMAIN_HINT.get(task.get("domain", ""), "")
    parts = []
    if docs:
        parts.append(f"Documents:\n{docs}")
    parts.append(f"Task: {q}" + (f"\n({hint})" if hint else ""))
    return "\n\n".join(parts)


def _upstream(role: str, outputs: dict[str, str]) -> list[tuple[str, str]]:
    ups = []
    if role in ("executor", "verifier") and "planner" in outputs:
        ups.append(("Plan", outputs["planner"]))
    if role == "verifier" and "executor" in outputs:
        ups.append(("Executor solution", outputs["executor"]))
    return ups


def build_messages(layout: str, role: str, task: dict, outputs: dict[str, str]) -> list[dict]:
    """Chat messages for `role` given upstream `outputs` (role -> text) under `layout`."""
    if layout not in LAYOUTS or role not in ROLES:
        raise ValueError(f"bad layout/role {layout}/{role}")
    shared = _shared(task)
    ups = _upstream(role, outputs)
    instr = ROLE_INSTR[role]
    if layout == "P0":
        user = shared + "".join(f"\n\n{k}:\n{v}" for k, v in ups)
        return [{"role": "system", "content": f"{instr}\n\n{COMMON}"}, {"role": "user", "content": user}]
    if layout == "P1":
        user = shared + f"\n\n{instr}" + "".join(f"\n\n{k}:\n{v}" for k, v in ups)
        return [{"role": "system", "content": COMMON}, {"role": "user", "content": user}]
    if layout == "P2":
        state = "".join(f"\n\n### {k}\n{v}" for k, v in ups)
        user = (
            "## Shared context\n"
            + shared
            + ("\n\n## Shared workflow state" + state if state else "")
            + f"\n\n## Agent-private instructions\n{instr}"
        )
        return [{"role": "system", "content": COMMON}, {"role": "user", "content": user}]
    # P3: append-only transcript (no upstream outputs, e.g. W3 fan-out: shared context + own instruction)
    if role != "planner" and "planner" not in outputs:
        return [{"role": "system", "content": COMMON}, {"role": "user", "content": shared + "\n\n" + instr}]
    msgs = [{"role": "system", "content": COMMON}, {"role": "user", "content": shared + "\n\n" + ROLE_INSTR["planner"]}]
    if role == "planner":
        return msgs
    msgs += [{"role": "assistant", "content": outputs["planner"]}, {"role": "user", "content": ROLE_INSTR["executor"]}]
    if role == "executor":
        return msgs
    msgs += [{"role": "assistant", "content": outputs["executor"]}, {"role": "user", "content": ROLE_INSTR["verifier"]}]
    return msgs


def shared_text(task: dict) -> str:
    return _shared(task)


def template_registry() -> dict:
    """Exact template text persisted with every run (hash goes into the run manifest)."""
    return {"COMMON": COMMON, "ROLE_INSTR": ROLE_INSTR, "DOMAIN_HINT": DOMAIN_HINT, "LAYOUTS": list(LAYOUTS)}
