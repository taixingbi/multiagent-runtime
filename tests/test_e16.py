"""E1.6 topology tests (offline, mock backend)."""

from __future__ import annotations

import itertools
import json

import pytest

from e1.client import MockClient
from e1.prompts import build_messages
from e1.tasks import synthetic_task
from e16.prompts import build
from e16.topology import Ctx, Spec, Workflow, partition_task, run_sequence, split

OUT = (128, 1024, 64)


def _task(seed=1):
    return synthetic_task(1200, seed, n_docs=8)


@pytest.mark.parametrize("layout", ["P0", "P2", "P3"])
def test_single_pass_messages_equal_e1(layout):
    t = {**_task(), "synthetic": False, "domain": "qa"}
    plan, cand = '{"facts":[],"assumptions":[],"subtasks":["a"]}', '{"reasoning":"r","intermediate":[],"answer":"x"}'
    assert build(layout, "planner", t, []) == build_messages(layout, "planner", t, {})
    assert build(layout, "executor", t, [("planner", plan)]) == build_messages(layout, "executor", t, {"planner": plan})
    assert build(layout, "verifier", t, [("planner", plan), ("executor", cand)]) == build_messages(
        layout, "verifier", t, {"planner": plan, "executor": cand})


def test_split_and_partition_preserve_totals():
    for tot, k in [(1024, 3), (64, 3), (7, 4), (1024, 8)]:
        s = split(tot, k)
        assert sum(s) == tot and len(s) == k and max(s) - min(s) <= 1
    t = _task()
    for k in (2, 4, 8):
        parts = partition_task(t, k)
        assert "\n\n".join(p["documents"] for p in parts) == t["documents"]
    with pytest.raises(ValueError):
        partition_task(synthetic_task(1200, 1, n_docs=2), 4)


@pytest.mark.parametrize("spec", [Spec("T1", out=OUT), Spec("T2", k=2, out=OUT), Spec("T2", k=4, out=OUT),
                                  Spec("T2", k=8, out=OUT), Spec("T2", k=4, context="partition", out=OUT),
                                  Spec("T3", n=2, out=OUT), Spec("T3", n=3, out=OUT),
                                  Spec("T4", k=2, n=2, out=OUT), Spec("T4", k=4, n=2, out=OUT)])
def test_matched_work_output_totals(tmp_path, spec):
    ctx = Ctx(MockClient(), tmp_path)
    w = run_sequence(ctx, spec, [_task(s) for s in range(3)])
    assert all(x["output_tokens"] == sum(OUT) for x in w)
    led = [json.loads(x) for x in (tmp_path / "request_ledger.jsonl").read_text().splitlines()]
    calls = {"T1": 3, "T2": 2 + spec.k, "T3": 1 + 2 * spec.n, "T4": 1 + spec.n * (spec.k + 1)}[spec.topology]
    assert len(led) == 3 * calls and all(r["fixed_output"] and not r["json_schema"] for r in led)


def test_unmatched_loop_grows_work(tmp_path):
    w = run_sequence(Ctx(MockClient(), tmp_path), Spec("T3", n=3, matched=False, out=OUT), [_task()])[0]
    assert w["output_tokens"] == OUT[0] + 3 * (OUT[1] + OUT[2])


def test_loop_p3_is_append_only(tmp_path):
    ctx = Ctx(MockClient(), tmp_path, layout="P3")
    run_sequence(ctx, Spec("T3", n=3, out=OUT), [_task()])
    man = [json.loads(x) for x in (tmp_path / "request_manifest.jsonl").read_text().splitlines()]
    for prev, cur in itertools.pairwise(man):
        m0, m1 = prev["messages"], cur["messages"]
        assert m1[: len(m0)] == m0, (prev["node"], cur["node"])
        assert m1[len(m0)] == {"role": "assistant", "content": prev["output_text"]}


class SleepClient(MockClient):
    """MockClient whose timestamps are real: it sleeps for the whole modelled request time."""

    def chat(self, messages, max_tokens, **kw):
        import time

        g = super().chat(messages, max_tokens, **kw)
        t0 = time.time()
        time.sleep(g.t_end - g.t_start)
        return g.__class__(g.text, g.prompt_tokens, g.completion_tokens, g.cached_tokens, t0,
                           t0 + (g.t_first - g.t_start), time.time(), g.status, g.finish_reason)


def test_fanout_dependencies_and_concurrency(tmp_path):
    cl = SleepClient(c_ms=5)  # each branch decodes 16 tokens: >= 80 ms, so branches must overlap
    ctx = Ctx(cl, tmp_path)
    wf = Workflow(ctx, Spec("T2", k=4, out=(8, 64, 8)), _task(), {})
    res = wf.run()
    led = {n["node"]: n for n in wf.nodes}
    pid = led["planner"]["request_id"]
    assert all(led[f"executor_{i}"]["depends_on"] == [pid] for i in range(4))
    assert sorted(led["verifier"]["depends_on"]) == sorted(led[f"executor_{i}"]["request_id"] for i in range(4))
    assert res["peak_inflight"] >= 2 and res["depth"] == 3
    assert res["critical_path_s"] <= res["wall_s"] + 1e-6 and res["critical_path_s"] < res["busy_s"]


def test_partition_branches_see_only_their_documents(tmp_path):
    ctx = Ctx(MockClient(), tmp_path, layout="P2")
    t = _task()
    run_sequence(ctx, Spec("T2", k=4, context="partition", out=OUT), [t])
    man = {m["node"]: m for m in map(json.loads, (tmp_path / "request_manifest.jsonl").read_text().splitlines())}
    parts = partition_task(t, 4)
    for i in range(4):
        u = man[f"executor_{i}"]["messages"][-1]["content"]
        assert parts[i]["documents"] in u and all(parts[j]["documents"] not in u for j in range(4) if j != i)
    assert t["documents"] in man["verifier"]["messages"][-1]["content"]


def test_redundant_mode_samples_with_distinct_seeds(tmp_path):
    ctx = Ctx(MockClient(), tmp_path, seed=5, exec_temperature=0.7)
    run_sequence(ctx, Spec("T2", k=3, mode="redundant"), [{**_task(), "synthetic": False, "domain": "qa"}])
    led = [json.loads(x) for x in (tmp_path / "request_ledger.jsonl").read_text().splitlines()]
    ex = [r for r in led if r["role"] == "executor"]
    assert all(r["temperature"] == 0.7 and r["json_schema"] and r["max_tokens"] == 768 for r in ex)


def test_hybrid_rounds_depend_on_previous_verdict(tmp_path):
    wf = Workflow(Ctx(MockClient(), tmp_path), Spec("T4", k=2, n=2, out=OUT), _task(), {})
    res = wf.run()
    led = {x["node"]: x for x in wf.nodes}
    v1 = led["verifier_it1"]["request_id"]
    assert all(led[f"executor_it2_{i}"]["depends_on"] == [v1] for i in range(2))
    assert sorted(led["verifier_it1"]["depends_on"]) == sorted(led[f"executor_it1_{i}"]["request_id"] for i in range(2))
    assert res["depth"] == 5 and res["n_calls"] == 7


def test_spec_validation_and_labels():
    assert Spec("T2", k=4, context="partition").label() == "T2k4p"
    assert Spec("T3", n=2, matched=False).label() == "T3n2u"
    assert Spec("T4", k=2, n=2).label() == "T4k2n2"
    with pytest.raises(AssertionError):
        Spec("T4", k=1, n=2)
    with pytest.raises(AssertionError):
        Spec("T1", k=2)
    with pytest.raises(AssertionError):
        Spec("T2", n=2)


def test_final_answer_rules():
    from e16.answers import final_answer

    cand = lambda a: json.dumps({"reasoning": "r", "intermediate": [], "answer": a})
    ver = lambda d, a=None: json.dumps({"rationale": "x", "decision": d, "answer": a})
    assert final_answer({"planner": "{}", "executor": cand("7"), "verifier": ver("accept")}) == ("7", "completed")
    assert final_answer({"executor": cand("7"), "verifier": ver("revise", "8")}) == ("8", "completed")
    assert final_answer({"executor": cand("7"), "verifier": ver("reject")})[1] == "rejected"
    assert final_answer({"executor": cand("7"), "verifier": "not json"})[1] == "invalid_output"
    # T2: accept without a verdict answer -> majority of candidates, ties -> lowest branch
    t2 = {f"executor_{i}": cand(a) for i, a in enumerate(["5", "6", "6", "5"])} | {"verifier": ver("accept")}
    assert final_answer(t2) == ("5", "completed")
    t2["executor_1"] = cand("5")
    assert final_answer(t2) == ("5", "completed")
    assert final_answer({**t2, "verifier": ver("accept", "9")}) == ("9", "completed")
    # T3 / T4: only the last round counts
    t3 = {"executor_it1": cand("1"), "verifier_it1": ver("revise", "2"), "executor_it2": cand("3"),
          "verifier_it2": ver("accept")}
    assert final_answer(t3) == ("3", "completed")
    t4 = {"executor_it1_0": cand("1"), "executor_it1_1": cand("1"), "verifier_it1": ver("accept"),
          "executor_it2_0": cand("4"), "executor_it2_1": cand("2"), "verifier_it2": ver("accept")}
    assert final_answer(t4) == ("4", "completed")


def test_e16_code_never_reads_gold_answers():
    import pathlib

    for p in pathlib.Path("src/e16").glob("*.py"):
        assert "references" not in p.read_text(), p


def test_main_manifest_names_are_unique_per_condition():
    import sys

    sys.path.insert(0, "scripts")
    import e16_make_manifests as mk

    fz = {"E_heavy": 1024, "E_loop": 256, "keep_k8": True, "b05": True}
    ms = mk.main_blocks(fz)
    assert {k: len(v["runs"]) for k, v in ms.items()} == {"B01": 15, "B02": 15, "B03": 18, "B04": 15, "B05": 3}
    seen = {}
    for blk, m in ms.items():
        for r in m["runs"]:
            parts = r["name"].split("_")
            if blk == "B05":
                continue
            key = tuple(parts[1:4]) + (r["seed"],)  # point, label, layout, seed: one run per condition and seed
            assert key not in seen, (r["name"], seen.get(key))
            seen[key] = r["name"]
            assert parts[1] == {"B03": "loop"}.get(blk, parts[1])
            assert (parts[1] == "loop") == (r["doc_words"] == mk.LOOP_DOC)
