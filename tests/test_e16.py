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
                                  Spec("T3", n=2, out=OUT), Spec("T3", n=3, out=OUT)])
def test_matched_work_output_totals(tmp_path, spec):
    ctx = Ctx(MockClient(), tmp_path)
    w = run_sequence(ctx, spec, [_task(s) for s in range(3)])
    assert all(x["output_tokens"] == sum(OUT) for x in w)
    led = [json.loads(x) for x in (tmp_path / "request_ledger.jsonl").read_text().splitlines()]
    calls = {"T1": 3, "T2": 2 + spec.k, "T3": 1 + 2 * spec.n}[spec.topology]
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


def test_spec_validation_and_labels():
    assert Spec("T2", k=4, context="partition").label() == "T2k4p"
    assert Spec("T3", n=2, matched=False).label() == "T3n2u"
    with pytest.raises(AssertionError):
        Spec("T1", k=2)
    with pytest.raises(AssertionError):
        Spec("T2", n=2)
