"""E1.8-Context: context construction (offline)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from e1 import roles
from e16.prompts import REVISE_NOTE, build
from e18c.context import COMPACT_REF, SUMMARY_HEAD, Context, Turn

TASK = {"task_id": "t", "domain": "qa", "question": "Q?", "documents": "doc text"}


def _ctx(compact, rounds=3):
    c = Context(TASK, "PLAN", compact=compact)
    hist = [("planner", "PLAN")]
    for r in range(1, rounds + 1):
        note = REVISE_NOTE if r > 1 else None
        c.turns.append(Turn("executor", note, f"c{r}", r))
        hist.append(("executor", f"c{r}", note))
        c.turns.append(Turn("verifier", None, f"v{r}", r))
        hist.append(("verifier", f"v{r}"))
    return c, hist


def test_full_equals_e16_p3():
    c, hist = _ctx(False)
    assert c.messages("executor", REVISE_NOTE) == build("P3", "executor", TASK, hist, REVISE_NOTE)


def test_compact_keeps_history_and_prefix():
    full, _ = _ctx(False)
    comp, _ = _ctx(True)
    mf, mc = full.messages("executor", REVISE_NOTE), comp.messages("executor", REVISE_NOTE)
    assert len(mf) == len(mc) and mf[:3] == mc[:3]  # same turns; never-compressed prefix identical
    assert [m["content"] for m in mf if m["role"] == "assistant"] == [m["content"] for m in mc if m["role"] == "assistant"]
    tmpl = roles.system_prompt("executor", "qa")
    assert sum(tmpl in m["content"] for m in mc) == 1  # full executor template sent once
    assert any(COMPACT_REF.format(Role="Executor") in m["content"] for m in mc)


def test_compact_is_append_only():
    c, _ = _ctx(True, rounds=2)
    before = c.messages("executor", REVISE_NOTE)[:-1]
    c.turns.append(Turn("executor", REVISE_NOTE, "c3", 3))
    after = c.messages("verifier", None)
    assert after[: len(before)] == before


def test_window_and_summary():
    c, _ = _ctx(True, rounds=3)
    c.window(1)
    assert {t.round for t in c.turns} == {3}
    m = c.messages("executor", REVISE_NOTE)
    assert roles.system_prompt("executor", "qa") in m[3]["content"]  # first occurrence in context gets full template
    c.compress("S")
    m = c.messages("executor", REVISE_NOTE)
    assert m[:3] == _ctx(True)[0].messages("executor", None)[:3] and m[3]["content"].startswith(SUMMARY_HEAD + "S")
