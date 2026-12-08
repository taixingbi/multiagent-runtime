"""E2 offline tests: placement rules (protocol §3), matrix validity, and the runtime on mock replicas."""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from e2_run import tasks_for

from e1.client import MockClient
from e2.cells import BY_NAME, CELLS, validate
from e2.placement import assign, issue_order, split_stage
from e2.runtime import Workflow


def test_matrix_valid_and_counts():
    validate()
    rows = sum(len(c.placements) for c in CELLS)
    wfs = sum(len(c.placements) * len(c.seeds) * c.n_tasks for c in CELLS)
    assert rows == 53 and wfs == 672


def test_b3_example_and_lpt():
    a = assign("T2", "B3", k=4, budgets=[256] * 4)
    assert [a[f"executor_{i}"] for i in range(4)] == [1, 1, 2, 2]
    assert a["planner"] == a["verifier"] == 1
    assert split_stage([768, 96, 96, 96]) == [1, 2, 2, 2]
    assert split_stage([448, 320, 192, 64]) == [1, 2, 2, 1]
    assert split_stage([None] * 5) == [1, 1, 1, 2, 2]


def test_b2_round_robin_issue_order():
    a = assign("T2", "B2", k=4)
    assert [a[n] for n in issue_order("T2", k=4)] == [1, 2, 1, 2, 1, 2]
    t4 = assign("T4", "B2", k=4, n=2)
    assert t4["verifier_it1"] == 2 and t4["verifier_it2"] == 1


@pytest.mark.parametrize("topo,n", [("T1", 1), ("T3", 4)])
def test_b3_equals_b1_in_serial_topologies(topo, n):
    assert assign(topo, "B3", n=n) == assign(topo, "B1G1", n=n)


def test_b2_never_equals_b3_in_matrix():
    for c in CELLS:
        if "B2" in c.placements and "B3" in c.placements:
            assert assign(c.topo, "B2", c.k, c.n, list(c.E) or None) != assign(c.topo, "B3", c.k, c.n, list(c.E) or None)


def _run(cell, pl, task, slices):
    cli = {1: MockClient(), 2: MockClient()}
    wf = Workflow(cli, cell, task, pl, {"placement": pl}, slices)
    res = wf.run()
    return wf, res


@pytest.mark.parametrize("name", [c.name for c in CELLS])
def test_runtime_all_cells_all_placements(name):
    c = BY_NAME[name]
    task, slices = tasks_for(c, c.seeds[0], (0, 1) if c.natural else None)[0]
    msgs = {}
    unc = {}
    for pl in c.placements:
        wf, res = _run(c, pl, task, slices)
        exp = assign(c.topo, pl, c.k, c.n, list(c.E) or None)
        assert {x["node"]: x["gpu"] for x in wf.ledger} == exp
        assert all(x["status"] == "ok" for x in wf.ledger)
        msgs[pl] = {m["node"]: m["messages"] for m in wf.manifest}
        unc[pl] = sum(v["uncached"] for v in res["per_gpu"].values())
        if c.fixed:
            assert sum(x["output_tokens"] for x in wf.ledger) == (c.P + sum(c.E) + c.V * max(c.n, 1))
    ref = next(iter(msgs.values()))
    for pl, m in msgs.items():  # identical prompts across placements: only the GPU differs
        assert m == ref, pl
    if "B1G1" in unc and "B2" in unc and c.warm == "none":
        assert unc["B2"] > unc["B1G1"]  # distribution recomputes the shared prefix on the second replica


def test_mapreduce_slices_stay_private():
    c = BY_NAME["MRk4_prefill"]
    task, slices = tasks_for(c, c.seeds[0], None)[0]
    wf, _ = _run(c, "B3", task, slices)
    m = {x["node"]: x["messages"] for x in wf.manifest}
    ver = "\n".join(x["content"] for x in m["verifier"])
    assert all(s[:80] not in ver for s in slices)
    assert slices[2][:80] in m["executor_2"][-1]["content"]


def test_runner_mock_end_to_end(tmp_path):
    name = "pytest_e2_mock"
    out = ROOT / "results/e2/_mock" / name
    if out.exists():
        for f in out.iterdir():
            f.unlink()
    r = subprocess.run([sys.executable, str(ROOT / "scripts/e2_run.py"), "--stage", "dev", "--cell",
                        "T2k4_heavy_L2048_warmG1", "--name", name, "--mock"], check=False, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    import json
    wfs = [json.loads(x) for x in (out / "workflows.jsonl").read_text().splitlines()]
    assert len(wfs) == 2 * 6 and {w["placement"] for w in wfs} == {"B2", "B3"}
    assert all(w["warm"] and w["warm"][0]["gpu"] == 1 for w in wfs)
