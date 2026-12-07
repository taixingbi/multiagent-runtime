"""Prompt layouts for E1.6 topologies: E1's P0 / P2 / P3, generalised to an ordered workflow history.

E1's `e1.prompts.build_messages` covers one pass of Planner -> Executor -> Verifier. Loops (T3) need the
executor to see an earlier candidate and verdict, and fan-out (T2) needs per-branch notes and per-branch
document partitions. This module rebuilds the same three layouts over an explicit history, reusing E1's
COMMON text, MAFB role templates (e1.roles) and upstream rendering, so a single pass is message-identical to E1
(unit-tested for P0 and P2/P3 on T1).

  history : list of (role, text | list[text]) or (role, text, note) visible to this call, in workflow order. A
            third element records the private note that call was issued with, so P3 re-renders its turn exactly.
  note    : optional agent-private line appended after the role template (branch id, revision hint).

P0 role-first : system = role template; user = TASK + MAFB input + upstream blocks (+ note). No shared prefix.
P2 sections   : system = COMMON; user = shared context / shared workflow state (blocks) / private instructions.
P3 transcript : system = COMMON; user = shared context + planner template; every earlier output is an
                assistant turn followed by the next role's template as a user turn; append-only.
"""

from __future__ import annotations

from e1 import roles
from e1.prompts import COMMON, _shared, mafb_input

LAYOUTS = ("P0", "P2", "P3")
REVISE_NOTE = "Revise your previous answer using the Verifier's feedback above."


def _instr(role: str, task: dict, note: str | None) -> str:
    t = roles.system_prompt(role, task.get("domain", "qa"))
    return t + ("\n\n" + note if note else "")


def _blocks(history: list[tuple[str, str | list[str]]]) -> list[str]:
    out = []
    for r, v, *_ in history:
        out += [roles.render_upstream(r, x) for x in (v if isinstance(v, list) else [v])]
    return out


def build(layout: str, role: str, task: dict, history: list[tuple[str, str | list[str]]],
          note: str | None = None) -> list[dict]:
    if layout not in LAYOUTS or role not in roles.ROLES:
        raise ValueError(f"bad layout/role {layout}/{role}")
    if layout == "P0":
        user = "\n\n".join([f"TASK:\n{mafb_input(task)}", *_blocks(history)] + ([note] if note else []))
        return [{"role": "system", "content": roles.system_prompt(role, task.get("domain", "qa"))},
                {"role": "user", "content": user}]
    shared = _shared(task)
    if layout == "P2":
        user = "## Shared context\n" + shared
        if history:
            user += "\n\n## Shared workflow state\n" + "\n\n".join(_blocks(history))
        user += "\n\n## Agent-private instructions\n" + _instr(role, task, note)
        return [{"role": "system", "content": COMMON}, {"role": "user", "content": user}]
    # P3 append-only transcript
    if not history:
        return [{"role": "system", "content": COMMON},
                {"role": "user", "content": shared + "\n\n" + _instr(role, task, note)}]
    msgs = [{"role": "system", "content": COMMON},
            {"role": "user", "content": shared + "\n\n" + _instr(history[0][0], task, None)}]
    for i, (_, v, *_n) in enumerate(history):
        msgs.append({"role": "assistant", "content": roles.as_text(v)})
        if i + 1 < len(history):
            nxt = history[i + 1]
            msgs.append({"role": "user", "content": _instr(nxt[0], task, nxt[2] if len(nxt) > 2 else None)})
        else:
            msgs.append({"role": "user", "content": _instr(role, task, note)})
    return msgs
