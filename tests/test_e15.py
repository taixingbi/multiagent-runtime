"""E1.5 driver, policy and leakage tests (mock backend only; no GPU)."""

from __future__ import annotations

import json
import threading
import time

import pytest

from e15.client import GuardedClient, MockStreamClient, TelemetryForbidden
from e15.driver import Dispatcher, RunCfg, TaskFactory, closed_loop, filler, open_loop
from e15.policies import (
    AdaptiveAIMD,
    ClientStats,
    FixedLimit,
    KVThreshold,
    LeakError,
    Native,
    Observation,
    ServerView,
    TokenBudget,
    WfInfo,
    make_policy,
)


def rows(p):
    return [json.loads(x) for x in p.read_text().splitlines()]


def cfg(tmp_path, wl="WL-A", mode="white", **kw):
    return RunCfg(MockStreamClient(), tmp_path, "t", wl, "P2", 8, 0.0, 3, mode, **kw)


def test_task_factory_deterministic_and_distinct():
    a, b = TaskFactory("WL-A", 300, 5), TaskFactory("WL-A", 300, 5)
    assert a.get(3, "long") == b.get(3, "long")
    assert a.get(3, "long")[0]["documents"] != a.get(4, "long")[0]["documents"]
    assert TaskFactory("WL-A", 300, 6).get(3, "long")[0]["documents"] != a.get(3, "long")[0]["documents"]
    assert filler("x", 1) == filler("x", 1) != filler("x", 2)


def test_closed_loop_runs_all_workflows_with_itl(tmp_path):
    c = cfg(tmp_path)
    out = closed_loop(c, TaskFactory("WL-A", 200, 1), concurrency=4, n_workflows=10, stagger_s=0)
    assert len(out) == 10 and all(r["status"] == "completed" for r in out)
    led = rows(tmp_path / "request_ledger.jsonl")
    assert len(led) == 30
    assert all(r["n_chunks"] == 8 and r["itl_mean_ms"] is not None for r in led)
    assert {r["role"] for r in led} == {"planner", "executor", "verifier"}
    # dependent stages carry the parent id
    by = {r["request_id"]: r for r in led}
    assert all(by[r["parent_request_id"]]["workflow_id"] == r["workflow_id"] for r in led if r["order"])


def test_wl_m_short_slots(tmp_path):
    c = cfg(tmp_path)
    out = closed_loop(c, TaskFactory("WL-A", 400, 1, short_words=50), concurrency=4, n_workflows=12, stagger_s=0,
                      short_slots=1)
    assert {r["cls"] for r in out} == {"short", "long"}
    assert all(r["cls"] == "short" for r in out if r["slot"] == 0)


def test_wl_i_is_independent(tmp_path):
    c = cfg(tmp_path, wl="WL-I")
    closed_loop(c, TaskFactory("WL-I", 200, 1), concurrency=2, n_workflows=4, stagger_s=0)
    man = rows(tmp_path / "request_manifest.jsonl")
    led = {r["request_id"]: r for r in rows(tmp_path / "request_ledger.jsonl")}
    for wid in {m["workflow_id"] for m in man}:
        ms = {m["role"]: "\n".join(x["content"] for x in m["messages"]) for m in man if m["workflow_id"] == wid}
        plan_out = next(m["output_text"] for m in man if m["workflow_id"] == wid and m["role"] == "planner")
        assert plan_out not in ms["executor"]  # no upstream output reaches the next request
        doc = lambda t: t.split("Document ")[1][:40]
        assert doc(ms["planner"]) != doc(ms["executor"])  # different documents per stage
    assert all(r["parent_request_id"] is None and r["independent"] for r in led.values())


def test_open_loop_native_vs_fixed_limit(tmp_path):
    slow = MockStreamClient(sleep_scale=1.0, a_ms=30, c_ms=5)
    c = RunCfg(slow, tmp_path / "f", "t", "WL-A", "P2", 4, 0.0, 9, "black")
    summ = open_loop(c, TaskFactory("WL-A", 100, 9), FixedLimit("black", limit=2), rate=40, duration_s=0.5,
                     drain_cap_s=20)
    wf = [r for r in rows(tmp_path / "f/workflows.jsonl") if r["status"] == "completed"]
    assert len(wf) == summ["offered"] and summ["incomplete_pending"] == 0
    # never more than 2 workflows overlapping in time
    ev = sorted([(r["admitted"], 1) for r in wf] + [(r["t_end"], -1) for r in wf])
    cur = peak = 0
    for _, d in ev:
        cur += d
        peak = max(peak, cur)
    assert peak <= 2
    assert all(r["latency_s"] >= r["admit_wait_s"] >= 0 for r in wf)


def test_leakage_prevented_in_black_and_app_modes(tmp_path):
    with pytest.raises(LeakError):
        KVThreshold("black", theta=0.8)
    with pytest.raises(LeakError):
        KVThreshold("app", theta=0.8)
    KVThreshold("white", theta=0.8)
    g = GuardedClient(MockStreamClient())
    for f in (g.metrics_text, g.reset_prefix_cache):
        with pytest.raises(TelemetryForbidden):
            f()
    with pytest.raises(TelemetryForbidden):
        g.tokenize([])
    c = cfg(tmp_path, mode="black")
    with pytest.raises(ValueError):
        Dispatcher(c, Native("black"), ServerView(MockStreamClient()))
    o = Dispatcher(c, Native("black"), None).obs()
    assert o.server is None and o.app is None
    c2 = cfg(tmp_path, mode="app", profile={"long": [3000, 3100, 3200]})
    o2 = Dispatcher(c2, Native("app"), None).obs()
    assert o2.server is None and o2.app["profile"]["long"] == [3000, 3100, 3200]


def test_black_mode_has_no_app_estimates(tmp_path):
    c = cfg(tmp_path, mode="black", profile={"long": [1, 2, 3]})
    from e15.driver import est_prompts

    assert est_prompts(c, "long") == []
    c.mode = "app"
    assert est_prompts(c, "long") == [1, 2, 3]


def _obs(running, **kw):
    return Observation("white", kw.pop("now", time.time()), kw.pop("client", ClientStats()), running, **kw)


def test_token_budget_and_threshold_and_aimd():
    w = lambda i, est: WfInfo(str(i), "long", 0.0, est, 64)
    tb = TokenBudget("app", budget=10_000)
    adm, _ = tb.decide([w(1, [4000]), w(2, [4000]), w(3, [4000])], _obs([]))
    assert [x.wid for x in adm] == ["1", "2"]
    kv = KVThreshold("white", theta=0.5)
    assert kv.decide([w(1, [])], _obs([], server={"kv": 0.7}))[0] == []
    assert len(kv.decide([w(1, [])], _obs([], server={"kv": 0.2}))[0]) == 1
    ai = AdaptiveAIMD("black", ttft_target_ms=500, start=8, beta=0.5, cooldown_s=0)
    ai.on_request_end(None, 0, 900, _obs([]))
    assert ai.limit == 4
    ai.on_request_end(None, 0, 100, _obs([]))
    assert ai.limit == pytest.approx(4.25)
    with pytest.raises(KeyError):
        make_policy("no_such_policy", "white", {})


def test_client_stats_learns_footprint_by_class():
    s = ClientStats()
    s.inflight_req = 2
    s.on_request_end(100, 3000, 12000, True, "long", 64)
    s.on_request_end(100, 700, 3000, True, "short", 64)
    assert s.learned == {"long": 3064, "short": 764} and s.inflight_req == 0


def test_kv_event_decoding():
    msgspec = pytest.importorskip("msgspec")
    from e15.kv_events import decode_batch

    payload = msgspec.msgpack.encode([12.5, [["BlockStored", [b"\x01\x02"], None, [1, 2, 3], 16, None],
                                             ["BlockRemoved", [b"\x01\x02"], "GPU"], ["AllBlocksCleared"]], 0])
    ts, ev = decode_batch(payload)
    assert ts == 12.5
    assert ev == [["S", ["0102"], None, [1, 2, 3]], ["R", ["0102"]], ["C"]]


def test_dispatcher_overhead_recorded(tmp_path):
    c = cfg(tmp_path, mode="white")
    d = Dispatcher(c, Native("white"), None)
    d.start()
    d.submit(WfInfo("x", "long", time.time(), [], 8), TaskFactory("WL-A", 50, 1).get(0, "long"))
    s = d.shutdown(10)
    assert s["decisions"] >= 1 and s["overhead_s"] >= 0 and threading.active_count() >= 1


def test_event_analysis_restore_and_parent_join(tmp_path):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import e15_analyze as an

    t = list(range(100, 148))  # 3 full blocks of 16
    b = lambda i: t[i * 16:(i + 1) * 16]
    ev = [{"recv_t": 1.0, "ev": [["C"]]},
          {"recv_t": 2.0, "ev": [["S", ["h0", "h1", "h2"], None, t]]},           # parent prefill stores 3 blocks
          {"recv_t": 5.5, "ev": [["R", ["h2"]]]},                                 # h2 evicted while child queued
          {"recv_t": 7.0, "ev": [["S", ["h2"], "h1", b(2)]]}]                     # child recomputes h2 (re-store)
    (tmp_path / "kv_events.jsonl").write_text("".join(json.dumps(x) + "\n" for x in ev))
    (tmp_path / "tokens.jsonl").write_text(json.dumps({"request_id": "p", "tokens": t + [1]}) + "\n"
                                           + json.dumps({"request_id": "c", "tokens": t + [2, 3]}) + "\n")
    led = [{"request_id": "p", "parent_request_id": None, "t_start": 1.5, "t_first": 2.5, "t_end": 4.0},
           {"request_id": "c", "parent_request_id": "p", "t_start": 5.0, "t_first": 7.5, "t_end": 8.0}]
    (tmp_path / "request_ledger.jsonl").write_text("".join(json.dumps(x) + "\n" for x in led))
    e = an.events(tmp_path, pool_blocks=3)
    assert e["ev_stored"] == 4 and e["ev_removed"] == 1 and e["ev_restored"] == 1 and e["ev_restored_tokens"] == 16
    assert e["ev_cached_peak_blocks"] == 3 and e["ev_peak_le_pool"] is True
    j = an.parent_eviction_join(tmp_path)
    assert j == {"dep_joined": 1, "dep_evicted_before_submit": 0, "dep_evicted_while_queued": 1, "dep_prefix_intact": 0}


def test_steady_state_window():
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import e15_analyze as an

    wfs = [{"arrival": float(i), "t_end": float(i) + 10, "status": "completed"} for i in range(30)]
    s = an.steady_state(wfs, c=5)
    assert s["ss_window_s"] == 29 - 14 and s["ss_completions"] == 15  # ends 15..29 fall in (14, 29]


def test_workflow_aware_priority_backfill_aging_and_leakage():
    from e15.policies import WorkflowAware

    w = lambda i, cls, est, t=0.0: WfInfo(str(i), cls, t, est, 64)
    p = WorkflowAware("app", pool_tokens=10_000, eta=1.0, age_s=30)
    running = [w(0, "long", [4000])]
    # long head does not fit (4,064 + 6,064 > 10k); a later short backfills
    adm, _ = p.decide([w(1, "long", [6000], 5.0), w(2, "short", [700], 6.0)], _obs(running, now=10.0))
    assert [x.wid for x in adm] == ["2"]
    # once the long head is aged it is served first and blocks backfill
    adm, _ = p.decide([w(1, "long", [6000], 0.0), w(2, "short", [700], 6.0)], _obs(running, now=31.0))
    assert adm == []
    # progress guarantee when idle
    adm, _ = p.decide([w(1, "long", [20000])], _obs([], now=1.0))
    assert [x.wid for x in adm] == ["1"]
    # white safety valve
    pw = WorkflowAware("white", pool_tokens=10_000, eta=1.0, kv_hi=0.9)
    assert pw.decide([w(2, "short", [700])], _obs(running, server={"kv": 0.95}))[0] == []
    with pytest.raises(LeakError):
        WorkflowAware("black", pool_tokens=1, eta=1.0)


def test_workflow_aware_ablations():
    from e15.policies import WorkflowAware

    w = lambda i, cls, est, t=0.0: WfInfo(str(i), cls, t, est, 64)
    pend = [w(1, "long", [3000], 0.0), w(2, "short", [700], 1.0)]
    p = WorkflowAware("app", pool_tokens=10_000, eta=1.0, age_s=None, class_priority=False)
    adm, _ = p.decide(pend, _obs([], now=100.0))
    assert [x.wid for x in adm] == ["1", "2"]  # arrival order, no aging
    p = WorkflowAware("app", pool_tokens=10_000, eta=1.0, age_s=None)
    assert [x.wid for x in p.decide(pend, _obs([], now=100.0))[0]] == ["2", "1"]
