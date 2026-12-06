"""E1.5s workload, controller and leakage tests (mock backend only; no GPU)."""

from __future__ import annotations

import dataclasses
import json
import time

import pytest

from e15.client import GuardedClient, MockStreamClient
from e15s import workload as W
from e15s.driver import Dispatcher, RunCfg, app_info, isolated, make_info, open_loop
from e15s.policies import (
    AppInfo,
    ClientStats,
    LeakError,
    Observation,
    TokenBudget,
    WfInfo,
    f_app,
    incremental_cost,
    make_policy,
    used_tokens,
)


def rows(p):
    return [json.loads(x) for x in p.read_text().splitlines()]


def test_trace_deterministic_and_matched_across_shapes():
    a = W.trace(W.stationary("W0", 1.2, 120), 7)
    assert a == W.trace(W.stationary("W0", 1.2, 120), 7)
    assert W.trace_sha(a) != W.trace_sha(W.trace(W.stationary("W0", 1.2, 120), 8))
    b = W.trace(W.stationary("OUT-L", 1.2, 120), 7)
    assert [x["t"] for x in a] == [x["t"] for x in b]  # same arrival times: only shapes differ


def test_burst_preserves_mean_and_concentrates_arrivals():
    tr = W.trace(W.stationary("W0", 1.0, 6000, [60, 9, 5]), 3)
    assert 0.9 < len(tr) / 6000 < 1.1
    on = sum(1 for x in tr if x["t"] % 60 < 9)
    assert 0.7 < on / len(tr) < 0.8  # expected 5 * 9 / 60 = 0.75
    with pytest.raises(ValueError):
        W.trace(W.stationary("W0", 1.0, 60, [60, 30, 3]), 1)  # k * on / cycle > 1


def test_hidden_output_lengths_bounded_and_not_declared():
    tr = W.trace(W.stationary("OUT-U", 1.0, 600), 5)
    outs = [o for x in tr for o in x["real_out"]]
    assert min(outs) >= 32 and max(outs) <= 512 and len(set(outs)) > 50
    assert all(x["out"] == 512 for x in tr)
    wf = tr[0]
    info = app_info(wf, W.tasks_for(5, wf), "5-00000")
    assert info.out_caps == [512, 512, 512]


def test_ramp_interpolates_shape_and_rate():
    sched = [{"t0": 0, "t1": 100, "shape": "W0", "rate": 1.0},
             {"t0": 100, "t1": 400, "shape": "W0", "to": "IN-L", "rate": 1.0, "rate_to": 0.5},
             {"t0": 400, "t1": 500, "shape": "IN-L", "rate": 0.5}]
    tr = W.trace(sched, 2)
    mid = [x for x in tr if 240 < x["t"] < 260]
    assert all(1700 < x["doc_words"] < 1900 for x in mid)
    assert {x["phase"] for x in tr} == {0, 1, 2}
    assert all(x["doc_words"] == 2400 for x in tr if x["t"] >= 400)


def test_shared_documents_are_a_prefix_and_counted_once():
    wf = W.trace(W.stationary("SH-90", 1.0, 30), 4)[:2]
    t0, t1 = W.tasks_for(4, wf[0])[0], W.tasks_for(4, wf[1])[0]
    assert t0["shared_doc_ids"] == t1["shared_doc_ids"] and len(t0["shared_doc_ids"]) == 9
    p = t0["documents"][: t0["shared_chars"]]
    assert t1["documents"].startswith(p)
    st = ClientStats()
    i0, i1 = (WfInfo(f"w{k}", "long", 0, app_info(w, W.tasks_for(4, w), f"w{k}")) for k, w in enumerate(wf))
    obs = Observation("app", time.time(), st, [i0])
    assert incremental_cost(i1, obs, [i0]) < f_app(i1, obs) * 0.4  # 90% of documents shared
    assert used_tokens(obs, [i1]) < f_app(i0, obs) + f_app(i1, obs)


def test_app_estimate_matches_chain_footprint_order():
    st = ClientStats()
    obs = Observation("app", time.time(), st, [])
    f = {}
    for name in ("W0", "IN-L", "IN-S", "OUT-L", "NR"):
        wf = W.trace(W.stationary(name, 1.0, 30), 1)[0]
        f[name] = f_app(WfInfo("x", "long", 0, app_info(wf, W.tasks_for(1, wf), "x")), obs)
    assert f["IN-S"] < f["W0"] < f["IN-L"] and f["OUT-L"] > f["W0"] + 900
    assert f["NR"] < f["W0"]  # independent stages: one prompt + cap resident at a time
    assert 3300 < f["IN-L"] < 3900  # E1.5 measured verifier 3,579 + 64


def test_leakage_rules():
    with pytest.raises(LeakError):
        make_policy("token_budget", "black", {"budget": 1})
    with pytest.raises(LeakError):
        make_policy("token_budget", "engine", {"budget": 1})
    make_policy("token_budget", "white", {"budget": 1})
    cfg = RunCfg(GuardedClient(MockStreamClient()), __import__("pathlib").Path("/tmp/e15s_test_unused"), "x", 1, "app")
    with pytest.raises(ValueError):
        Dispatcher(cfg, make_policy("native", "app", {}), server_view=object())


def test_controller_sees_no_trace_only_fields(tmp_path):
    wf = W.trace(W.stationary("OUT-U", 1.0, 30), 9)[0]
    cfg_b = RunCfg(MockStreamClient(), tmp_path / "b", "b", 9, "black")
    cfg_a = RunCfg(MockStreamClient(), tmp_path / "a", "a", 9, "app")
    ib, ia = make_info(cfg_b, wf, W.tasks_for(9, wf), 0.0), make_info(cfg_a, wf, W.tasks_for(9, wf), 0.0)
    assert ib.app is None and ia.app is not None
    seen = {f.name for f in dataclasses.fields(WfInfo)} | {f.name for f in dataclasses.fields(AppInfo)}
    assert not seen & {"phase", "real_out", "t", "t_offer", "doc_words", "share"}
    assert wf["real_out"] != ia.app.out_caps


def test_token_budget_fifo_and_idle_admission():
    st = ClientStats()
    mk = lambda i, words: WfInfo(f"w{i}", "long", 0, AppInfo(3, [64] * 3, [words], False))
    p = TokenBudget("app", budget=5000)
    obs = Observation("app", 0, st, [])
    a, _ = p.decide([mk(0, 40000), mk(1, 100)], obs)
    assert [w.wid for w in a] == ["w0"]  # oversize head admitted when idle; FIFO blocks the rest
    obs = Observation("app", 0, st, [mk(9, 25000)])  # ~4,860 tokens held
    assert p.decide([mk(1, 100)], obs)[0] == []


@pytest.mark.parametrize("shape,policy,mode,args", [
    ("W0", "token_budget", "app", {"budget": 20000}),
    ("NR", "fixed", "black", {"limit": 3}),
    ("MIX-50", "aimd", "black", {"ttft_target_ms": 2000}),
    ("OUT-U", "native", "black", {}),
])
def test_open_loop_mock_end_to_end(tmp_path, shape, policy, mode, args):
    tr = W.trace(W.stationary(shape, 3.0, 4), 11)
    client = MockStreamClient() if mode in ("engine", "white") else GuardedClient(MockStreamClient())
    cfg = RunCfg(client, tmp_path, "t", 11, mode)
    s = open_loop(cfg, tr, make_policy(policy, mode, args), drain_cap_s=30)
    wfs = rows(tmp_path / "workflows.jsonl")
    assert s["offered"] == len(tr) == len(wfs) and all(w["status"] == "completed" for w in wfs)
    led = rows(tmp_path / "request_ledger.jsonl")
    assert len(led) == 3 * len(tr)
    by = {(r["workflow_id"], r["order"]): r for r in led}
    for wf in tr:
        for s_ in range(3):
            assert by[(f"11-{wf['i']:05d}", s_)]["max_tokens"] == wf["real_out"][s_]
    assert rows(tmp_path / "sched_trace.jsonl")


def test_isolated_runs_back_to_back(tmp_path):
    tr = W.trace(W.stationary("SHORT", 1.0, 100), 12)[:4]
    cfg = RunCfg(GuardedClient(MockStreamClient()), tmp_path, "i", 12, "black")
    isolated(cfg, tr)
    wfs = rows(tmp_path / "workflows.jsonl")
    assert [w["i"] for w in wfs] == [0, 1, 2, 3] and all(w["admit_wait_s"] == 0 for w in wfs)
    assert all(w["doc_words"] == 300 for w in wfs)


def test_downstream_manifests_from_tables(tmp_path, monkeypatch):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import e15s_make_manifests as mk

    v = {"W0": 5600, "IN-S": 3400, "IN-L": 10200, "OUT-M": 6300, "OUT-L": 7300, "EQ-P": 10000, "EQ-D": 5500,
         "OUT-U": 5800, "SH-50": 5700, "SH-90": 5700, "NR": 5700, "SHORT": 2200}
    (tmp_path / "b00.json").write_text(json.dumps({"lambda0": 1.1, "F_W0": 2090,
                                                   "slo": {k: {"V_total": x} for k, x in v.items()}}))
    monkeypatch.setattr(mk, "TAB", tmp_path)
    assert [len(m["runs"]) for m in mk.manifests().values()] == [36, 34]
    (tmp_path / "b01_cal.json").write_text(json.dumps({"best": {"fixed": {"limit": 14}, "aimd": {"ttft_target_ms": 2000},
                                                                "token_budget": {"budget": 25080}}}))
    (tmp_path / "b01_orc.json").write_text(json.dumps({"best": {w: {"budget": 1} for w in mk.WORKLOADS if w != "W0"}}))
    m = mk.manifests()
    assert [len(x["runs"]) for x in m.values()] == [36, 34, 60, 237]
    names = [r["name"] for x in m.values() for r in x["runs"]]
    assert len(names) == len(set(names))
    b01 = m["B01"]["runs"]
    rate = {r["name"].split("_")[1]: r["rate"] for r in b01}
    assert rate["W0"] == 1.1 and rate["R13"] == 1.43 and rate["EQD"] == round(1.1 * 5600 / 5500, 4)
    assert rate["MIX50"] == round(1.1 * 5600 / 3900, 4)
    seeds = {r["seed"] for r in b01}
    assert seeds == {831, 832, 833}
    for wid in ("W0", "INL"):  # matched traces: every controller of one workload and seed has identical arrivals
        assert len({(r["shape"], r["rate"], str(r.get("burst"))) for r in b01 if r["name"].split("_")[1] == wid}) == 1


def test_every_evaluated_shape_resolves_to_an_isolated_slo():
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import e15s_make_manifests as mk
    import e15s_metrics as M

    for wl, (shape, _, _) in mk.WORKLOADS.items():
        target = M.SLO_SHAPE.get(shape, shape)
        assert target in mk.ISO_SHAPES, (wl, shape)
        if target != shape:  # an alias must be the same long-class shape (only the short fraction differs)
            assert dataclasses.replace(W.SHAPES[shape], short_frac=0.0) == W.SHAPES[target], (shape, target)
    assert "SHORT" in mk.ISO_SHAPES
