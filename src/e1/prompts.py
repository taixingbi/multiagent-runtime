"""Prompt layouts P0-P3 for the Planner -> Executor -> Verifier workflow.

Role instructions are the MultiAgentFailBench v1 templates (e1.roles, E-D05), unmodified, with the domain
answer format filled in. Upstream outputs are rendered as MAFB "UPSTREAM <TYPE> FROM <ROLE>:" blocks. Every
layout gives each role the same information (role template, task, documents, visible upstream outputs);
only ordering and message structure differ. Nothing here ever sees reference answers.

P0  original (MAFB-native AgentSpec.build_context): system = role template;
    user = "TASK:\n" + MAFB task input (question, then context) + upstream blocks.
P1  shared-first: system = COMMON; user = shared task context (documents first, then question),
    then role template + upstream blocks.
P2  explicit sections: system = COMMON; user = [shared context][shared workflow state = upstream blocks]
    [agent-private instructions = role template].
P3  workflow-aware append-only transcript: system = COMMON; user = shared context + planner template; each
    agent's raw output becomes an assistant turn and the next role's template a new user turn, so each
    request's message list extends the previous request's (prefix-preserving across dependent requests).
"""

from __future__ import annotations

from e1 import roles
from e1.roles import ROLES

LAYOUTS = ("P0", "P1", "P2", "P3")

COMMON = (
    "You are one agent in a multi-agent pipeline: a Planner prepares the work, an Executor produces the "
    "answer, and a Verifier checks it. The shared task comes first; your own role instructions and output "
    "format follow it and take precedence for your response."
)


def mafb_input(task: dict) -> str:
    """The task input as MultiAgentFailBench normalizes it (question first, then context)."""
    q, docs = task["question"], task.get("documents") or ""
    if task.get("domain") == "math" or not docs:
        return q
    return f"Question: {q}\n\nContext:\n{docs}"


def _shared(task: dict) -> str:
    """Shared-first task context for P1-P3: documents first (shareable across tasks, e.g. W5), then question."""
    q, docs = task["question"], task.get("documents") or ""
    if task.get("domain") == "math" or not docs:
        return f"TASK:\n{q}"
    return f"TASK:\nContext:\n{docs}\n\nQuestion: {q}"


def _instr(role: str, task: dict) -> str:
    return roles.system_prompt(role, task.get("domain", "qa"))


def build_messages(layout: str, role: str, task: dict, outputs: dict[str, str | list[str]]) -> list[dict]:
    """Chat messages for `role` given upstream raw `outputs` (role -> text) under `layout`."""
    if layout not in LAYOUTS or role not in ROLES:
        raise ValueError(f"bad layout/role {layout}/{role}")
    ups = roles.upstream_blocks(role, outputs)
    instr = _instr(role, task)
    if layout == "P0":
        user = "\n\n".join([f"TASK:\n{mafb_input(task)}", *ups])
        return [{"role": "system", "content": instr}, {"role": "user", "content": user}]
    shared = _shared(task)
    if layout == "P1":
        user = "\n\n".join([shared, instr, *ups])
        return [{"role": "system", "content": COMMON}, {"role": "user", "content": user}]
    if layout == "P2":
        user = "## Shared context\n" + shared
        if ups:
            user += "\n\n## Shared workflow state\n" + "\n\n".join(ups)
        user += "\n\n## Agent-private instructions\n" + instr
        return [{"role": "system", "content": COMMON}, {"role": "user", "content": user}]
    # P3: append-only transcript. Without upstream outputs (e.g. W3 fan-out) it is shared context + own role.
    if role != "planner" and "planner" not in outputs:
        return [{"role": "system", "content": COMMON}, {"role": "user", "content": shared + "\n\n" + instr}]
    msgs = [{"role": "system", "content": COMMON},
            {"role": "user", "content": shared + "\n\n" + _instr("planner", task)}]
    if role == "planner":
        return msgs
    msgs += [{"role": "assistant", "content": roles.as_text(outputs["planner"])}, {"role": "user", "content": _instr("executor", task)}]
    if role == "executor":
        return msgs
    msgs += [{"role": "assistant", "content": roles.as_text(outputs["executor"])}, {"role": "user", "content": instr}]
    return msgs


def shared_text(task: dict) -> str:
    return _shared(task)


def template_registry() -> dict:
    """Exact template text persisted with every run (its hash goes into the run manifest)."""
    return {
        "COMMON": COMMON,
        "LAYOUTS": list(LAYOUTS),
        "ROLE_TEMPLATES": {r: roles.template(r) for r in ROLES},
        "ANSWER_FORMATS": roles.answer_formats(),
        "DOMAIN_FORMAT": roles.DOMAIN_FORMAT,
        "VISIBLE": {k: list(v) for k, v in roles.VISIBLE.items()},
        "RESPONSE_FORMATS": {r: roles.response_format(r) for r in ROLES},
        "source": "MultiAgentFailBench prompt_set v1, see src/e1/vendor/mafb_v1/PROVENANCE.json",
    }
