import json

from e1 import roles
from e1.cache_sim import BlockCache, SimRequest, block_hashes, hit_rate, replay
from e1.client import MockClient, mock_tokenize
from e1.evaluate import adherence, final_answer, score, verifier_effect
from e1.prompts import LAYOUTS, build_messages
from e1.tasks import synthetic_task, synthetic_w5
from e1.workflow import RunCtx, run_concurrent, run_w2, run_w3, run_w6

TASK = {"task_id": "t1", "domain": "qa", "question": "Who?", "documents": "[1] Doc one text here.", "synthetic": False}
OUTS = {"planner": '{"facts": ["f"], "assumptions": [], "subtasks": ["a", "b"]}',
        "executor": '{"reasoning": "work", "intermediate": [], "answer": "x"}'}


def _lcp(a, b):
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def test_layouts_carry_same_information():
    for lay in LAYOUTS:
        for role in ("planner", "executor", "verifier"):
            m = build_messages(lay, role, TASK, OUTS)
            text = "\n".join(x["content"] for x in m)
            assert "Who?" in text and "Doc one" in text and roles.system_prompt(role, "qa") in text
            if role in ("executor", "verifier"):
                assert '"subtasks"' in text  # plan visible
            if role == "verifier":
                assert '"answer"' in text and '"x"' in text  # candidate visible


def test_p3_is_append_only_and_p0_is_role_first():
    p = build_messages("P3", "planner", TASK, OUTS)
    e = build_messages("P3", "executor", TASK, OUTS)
    v = build_messages("P3", "verifier", TASK, OUTS)
    assert e[: len(p)] == p and v[: len(e)] == e
    a, b = mock_tokenize(build_messages("P0", "planner", TASK, {})), mock_tokenize(build_messages("P0", "executor", TASK, {}))
    c, d = mock_tokenize(build_messages("P1", "planner", TASK, {})), mock_tokenize(build_messages("P1", "executor", TASK, {}))
    assert _lcp(a, b) < _lcp(c, d)


def test_block_hash_chain_and_full_blocks_only():
    t = list(range(40))
    h = block_hashes(t)
    assert len(h) == 2 and block_hashes(t[:32]) == h
    t2 = [99] + t[1:]
    assert block_hashes(t2)[1] != h[1]  # chain: change in block 0 changes block 1


def test_replay_lru_reuse_and_eviction_order():
    a = list(range(64))
    reqs = [SimRequest("r1", 0, 1, a), SimRequest("r2", 2, 3, a + [500] * 16)]
    res = replay(reqs, capacity_blocks=100)
    assert res[0].cached_tokens == 0 and res[1].cached_tokens == 64
    # identical full-block prompt: last block recomputed
    res = replay([SimRequest("r1", 0, 1, a), SimRequest("r2", 2, 3, a)], 100)
    assert res[1].cached_tokens == 48
    c = BlockCache(4)
    hs = block_hashes(list(range(64)))
    c.acquire(hs, 0, 0)
    c.release(hs)
    assert next(iter(c.free)) == hs[-1]  # tail evicted first


def test_opt_never_worse_than_lru():
    import random

    rnd = random.Random(0)
    docs = [[rnd.randrange(1000) for _ in range(160)] for _ in range(6)]
    reqs = [SimRequest(f"r{i}", i, i + 0.5, docs[rnd.randrange(6)] + [i] * 20) for i in range(60)]
    lru, opt = hit_rate(replay(reqs, 25)), hit_rate(replay(reqs, 25, policy="opt"))
    assert opt >= lru


def test_evaluator_and_adherence():
    ex = OUTS["executor"]
    assert final_answer({"executor": ex}) == ("x", "completed")
    assert final_answer({"executor": ex, "verifier": '{"rationale":"","decision":"accept","answer":null}'})[0] == "x"
    assert final_answer({"executor": ex, "verifier": '{"rationale":"","decision":"revise","answer":"y"}'})[0] == "y"
    assert final_answer({"executor": ex, "verifier": '{"rationale":"","decision":"reject","answer":null}'}) == (
        None, "rejected")
    assert final_answer({"executor": "Final answer: x"}) == (None, "invalid_output")
    assert final_answer({"executor": "```json\n" + ex + "\n```"})[0] == "x"  # MAFB fence tolerance
    assert score("math", "$1,018", "1018")["correct"]
    assert score("qa", "the Eiffel Tower", "Eiffel tower")["em"] == 1.0
    assert adherence("planner", OUTS["planner"])["role_ok"]
    assert not adherence("planner", '{"subtasks": ["a"], "answer": "3"}')["role_ok"]
    assert not adherence("executor", "x " + ex)["json_only"] and adherence("executor", "x " + ex)["parsed"]
    assert adherence("verifier", '{"rationale":"r","decision":"revise","answer":"3"}')["decision"] == "revise"
    assert not adherence("verifier", '{"rationale":"r","decision":"revise","answer":null}')["role_ok"]
    assert verifier_effect(True, False, "revise") == "broke" and verifier_effect(False, True, "revise") == "fixed"


def test_mock_workflows_trace_schema(tmp_path):
    cl = MockClient()
    ctx = RunCtx(cl, "test", "P3", tmp_path)
    r = run_w2(ctx, TASK)
    assert set(r["outputs"]) == {"planner", "executor", "verifier"}
    run_w3(ctx, TASK, k=3)
    run_w6(ctx, TASK, k=2)
    run_concurrent(ctx, [synthetic_task(200, s) for s in range(4)], 2, "W4")
    led = [json.loads(x) for x in (tmp_path / "request_ledger.jsonl").read_text().splitlines()]
    man = [json.loads(x) for x in (tmp_path / "request_manifest.jsonl").read_text().splitlines()]
    assert len(led) == len(man) == 3 + 3 + 4 + 12
    need = {"workflow_id", "agent_id", "role", "parent_request_id", "order", "depends_on", "input_tokens",
            "output_tokens", "cached_tokens", "t_start", "t_end", "ttft_ms", "e2e_ms", "status"}
    assert all(need <= set(x) for x in led)
    w2 = [x for x in led if x["workload"] == "W2"]
    assert w2[1]["parent_request_id"] == w2[0]["request_id"]
    assert w2[2]["cached_tokens"] > 0  # P3 verifier reuses executor prompt in the mock APC


def test_w5_shared_prefix():
    ts = synthetic_w5(3, 400, 0.5, seed=1)
    a, b = ts[0]["documents"], ts[1]["documents"]
    assert _lcp(a, b) > 0.3 * len(a) and a != b


def test_no_reference_access_outside_evaluate():
    import pathlib

    for p in pathlib.Path("src/e1").glob("*.py"):
        if p.name != "evaluate.py":
            assert "references" not in p.read_text().replace("references live", ""), p


def test_p0_is_mafb_native_build_context():
    """P0 reproduces MultiAgentFailBench AgentSpec.build_context: system = template, user = TASK + UPSTREAM."""
    m = build_messages("P0", "executor", TASK, OUTS)
    assert m[0] == {"role": "system", "content": roles.system_prompt("executor", "qa")}
    assert m[1]["content"].startswith("TASK:\nQuestion: Who?\n\nContext:\n[1] Doc one")
    assert '\n\nUPSTREAM PLAN FROM PLANNER:\n{"assumptions":[],"facts":["f"],"subtasks":["a","b"]}' in m[1]["content"]
    assert "<<ANSWER_FORMAT>>" not in m[0]["content"]


def test_vendored_mafb_files_match_provenance():
    import hashlib
    import importlib.resources as ir

    d = ir.files("e1.vendor.mafb_v1")
    prov = json.loads(d.joinpath("PROVENANCE.json").read_text())
    for name, sha in prov["sha256"].items():
        assert hashlib.sha256(d.joinpath(name).read_bytes()).hexdigest() == sha, name
    # planner has no answer-format slot, so MAFB's prompt_hash is the template's own sha256
    assert roles.contracts()["planner"]["prompt_hash"] == "sha256:" + prov["sha256"]["planner_v1.txt"]


def test_response_format_requested_only_for_real_runs(tmp_path):
    class Rec:
        def __init__(self):
            self.inner, self.rfs = MockClient(), []

        def chat(self, *a, **k):
            self.rfs.append(k.get("response_format"))
            return self.inner.chat(*a, **k)

    c = Rec()
    run_w2(RunCtx(c, "t", "P0", tmp_path / "a"), TASK)
    assert [rf["json_schema"]["name"] for rf in c.rfs] == ["plan_output", "candidate_output", "verdict_output"]
    c.rfs.clear()
    run_w2(RunCtx(c, "t", "P0", tmp_path / "b", fixed_output=16), TASK)
    assert c.rfs == [None, None, None]


def test_w6_candidates_rendered_as_separate_blocks(tmp_path):
    ctx = RunCtx(MockClient(), "t", "P2", tmp_path)
    r = run_w6(ctx, TASK, k=2)
    assert isinstance(r["outputs"]["executor"], list) and len(r["outputs"]["executor"]) == 2
    man = [json.loads(x) for x in (tmp_path / "request_manifest.jsonl").read_text().splitlines()]
    v = next(m for m in man if m["role"] == "verifier")
    assert v["messages"][1]["content"].count("UPSTREAM CANDIDATE FROM EXECUTOR:") == 2


def test_stats_units_and_tests():
    from e1.stats import bootstrap_ci, diff_ci, mcnemar_exact, pct, summary

    assert pct([1, 2, 3, 4], 50) == 2.5 and summary([])["n"] == 0
    p, lo, hi = bootstrap_ci([10.0, 12.0, 11.0])
    assert lo <= p <= hi
    assert bootstrap_ci([5.0])[1] is None  # a single run has no CI
    d = diff_ci([10, 11, 12], [20, 21, 22])
    assert d["lo"] > 0 and d["diff"] == 10 and abs(d["ratio"] - 21 / 11) < 1e-9
    a = {f"t{i}": True for i in range(20)}
    b = dict(a) | {f"t{i}": False for i in range(8)}
    r = mcnemar_exact(a, b)
    assert r["b_breaks"] == 8 and r["b_fixes"] == 0 and r["p_value"] < 0.01
    assert mcnemar_exact(a, a)["p_value"] == 1.0


def test_aggregate_summarize_and_scoring(tmp_path):
    import importlib.util
    import pathlib

    spec = importlib.util.spec_from_file_location("agg", pathlib.Path("scripts/aggregate.py"))
    agg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(agg)
    run = tmp_path / "R"
    ctx = RunCtx(MockClient(), "R", "P1", run)
    task = {"task_id": "m1", "domain": "math", "question": "2+40?", "documents": "", "synthetic": False}
    w = run_w2(ctx, task)
    (run / "workflows.jsonl").write_text(json.dumps({"task_id": "m1", **w}) + "\n")
    (run / "meta.json").write_text(json.dumps({"name": "B05_x", "wall_s": 1.0, "server_cache_config": {},
                                               "args": {"workload": "W2", "layout": "P1", "tasks": "real",
                                                        "concurrency": 1, "seed": 0}}))
    sc = agg.score_run(run, {"m1": {"answer": "42"}}, {"m1": task})
    assert sc[0]["correct"] and sc[0]["verifier_effect"] == "kept_correct" and sc[0]["termination"] == "completed"
    row = agg.summarize(run, sc)
    assert row["requests"] == 3 and row["failed"] == 0 and row["accuracy"] == 1.0 and row["wf_per_s"] == 1.0
    assert 0 <= row["token_cached_frac"] <= 1 and row["ttft_n"] == 3


def test_response_format_property_order_matches_mafb():
    """Grammar-constrained decoding emits keys in schema order: reasoning must precede the answer (E-D12)."""
    want = {"planner": ["facts", "assumptions", "subtasks"], "executor": ["reasoning", "intermediate", "answer"],
            "verifier": ["rationale", "decision", "answer"]}
    for role, keys in want.items():
        assert list(roles.response_format(role)["json_schema"]["schema"]["properties"]) == keys
        assert list(roles.FIELDS[roles.OUTPUT_TYPE[role]]) == keys
