"""E1.8-Context: context construction for loop/hybrid workflows under five strategies (docs/e1_8_context_protocol.md).

A workflow's history is a list of turns after the Planner. A turn is the instruction a call was issued with and
the output it produced:  Turn(role, note, output) with role in {"executor", "verifier"} and output a str
(executor/verifier) or a list of str (hybrid executors, rendered as one assistant turn like E1.6).

Every context starts with the never-compressed prefix:
    system COMMON | user: shared task context + full Planner template | assistant: planner output
then (optionally) a summary block, then the retained turns, then the current call's instruction.

  A   layout "full":    every turn re-sends the full MAFB role template (identical to E1.6 P3; unit-tested).
  A2  layout "compact": a role's full template is sent the first time that role appears in the context; later
                        turns of the same role send COMPACT_REF instead. History is complete and append-only.
  B1  compact + window: only the most recent `window` completed rounds are kept (older turns dropped).
  C2  compact + periodic summary; D80/D60 compact + threshold summary: earlier turns are replaced by a summary.

The summary sits right after the planner turn, so the prefix (system, shared context, planner turn) stays cached.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from e1 import roles
from e1.prompts import COMMON, _shared

COMPACT_REF = ("[{Role} turn: follow the same {Role} instructions and output format given earlier in this "
               "conversation.]")
SUMMARY_HEAD = "SUMMARY OF EARLIER ROUNDS (written by the Summarizer; earlier turns were removed):\n"
SUMMARIZER_INSTR = ("You are the Summarizer of this multi-agent pipeline. Summarize the workflow history above for "
                    "the next round. Preserve all key facts, evidence, constraints, unresolved issues, the latest "
                    "verifier feedback, and any codes or identifiers exactly. Write plain text.")
PROBE_INSTR = "What is the reference code that was given to the Executor in round 1? Answer with the code only."


@dataclass
class Turn:
    role: str
    note: str | None
    output: str | list[str]
    round: int


@dataclass
class Context:
    """The retained conversation state of one workflow."""
    task: dict
    plan: str
    compact: bool
    turns: list[Turn] = field(default_factory=list)
    summary: str | None = None

    def instr(self, role: str, note: str | None, seen: set[str]) -> str:
        if self.compact and role in seen:
            t = COMPACT_REF.format(Role=role.capitalize())
        else:
            t = roles.system_prompt(role, self.task.get("domain", "qa"))
        seen.add(role)
        return t + ("\n\n" + note if note else "")

    def messages(self, role: str | None, note: str | None, final_instr: str | None = None) -> list[dict]:
        """Messages for the next call: `role` with `note`, or a non-agent instruction (summarizer, probe)."""
        seen = {"planner"}
        msgs = [{"role": "system", "content": COMMON},
                {"role": "user", "content": _shared(self.task) + "\n\n" +
                 roles.system_prompt("planner", self.task.get("domain", "qa"))},
                {"role": "assistant", "content": self.plan}]
        lead = SUMMARY_HEAD + self.summary + "\n\n" if self.summary else ""
        for t in self.turns:
            msgs.append({"role": "user", "content": lead + self.instr(t.role, t.note, seen)})
            msgs.append({"role": "assistant", "content": roles.as_text(t.output)})
            lead = ""
        last = final_instr if final_instr is not None else self.instr(role, note, seen)
        msgs.append({"role": "user", "content": lead + last})
        return msgs

    def window(self, rounds: int) -> None:
        """Keep only the turns of the most recent `rounds` completed rounds."""
        done = sorted({t.round for t in self.turns})
        keep = set(done[-rounds:]) if rounds else set()
        self.turns = [t for t in self.turns if t.round in keep]

    def compress(self, summary: str) -> None:
        self.summary = summary
        self.turns = []
