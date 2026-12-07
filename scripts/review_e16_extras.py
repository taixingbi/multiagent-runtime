"""Research review (2026-12-07): descriptive post-hoc analyses of existing E1.6 data. CPU only, no new runs.

  uv run python scripts/review_e16_extras.py  -> results/review/e16_extras.json

Everything here is EXPLORATORY and post hoc. It reads only frozen raw data; it changes no E1.6 table, rule or
verdict. Gold answers are read locally (as in scripts/e16_quality.py).

1. Fan-out batching: per-step decode time of the executor phase vs k, and an Amdahl-style prediction of the
   wall ratio from the serial P/V share and the measured step slowdown.
2. Loop context growth: per-iteration input / cached / uncached tokens and request time, P0 vs P3 (B03).
3. Natural regime (B05): verifier decisions per topology, revise outcomes, T2k4r candidate agreement and
   quality by agreement, per-task latency distribution, and output-token demand.
4. Pilot (B00) vs confirmatory ratios for the same contrasts.
5. Within-run spread (CV of workflow wall time) as a determinism check.
"""

from __future__ import annotations

import json
import statistics as st
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts")]
from e1 import roles
from e1.evaluate import load_references, score
from e16.answers import _key, final_answer

RAW = ROOT / "results/e1_6/raw"
OUT = ROOT / "results/review"


def ledger(run: Path) -> list[dict]:
    return [json.loads(x) for x in (run / "request_ledger.jsonl").read_text().splitlines()]


def wf_rows(run: Path) -> list[dict]:
    return [json.loads(x) for x in (run / "workflows.jsonl").read_text().splitlines()]


def med(xs):
    xs = [x for x in xs if x is not None]
    return st.median(xs) if xs else None


def fanout() -> dict:
    """Executor-phase decode step time vs k (B01/B02, P3, seeds pooled by median of run medians)."""
    out = {}
    for point, exec_tok in (("heavy", 1024), ("light", 256)):
        rows = {}
        for k in (1, 2, 4, 8):
            lab = "T1" if k == 1 else f"T2k{k}"
            runs = sorted(RAW.glob(f"main/B0[12]_{point}_{lab}_P3_s91*"))
            if not runs:
                continue
            ex_phase, serial, step, wall = [], [], [], []
            for r in runs:
                by = defaultdict(list)
                for q in ledger(r):
                    by[q["workflow_id"]].append(q)
                for qs in by.values():
                    ex = [q for q in qs if q["role"] == "executor"]
                    pv = [q for q in qs if q["role"] != "executor"]
                    t0, t1 = min(q["t_start"] for q in ex), max(q["t_end"] for q in ex)
                    ex_phase.append(t1 - t0)
                    serial.append(sum(q["e2e_ms"] for q in pv) / 1000)
                    # decode step time: mean over branches of (t_end - t_first) / (output - 1)
                    step.append(st.mean((q["t_end"] - q["t_first"]) / max(q["output_tokens"] - 1, 1) for q in ex))
                    wall.append(max(q["t_end"] for q in qs) - min(q["t_start"] for q in qs))
            rows[k] = {"exec_phase_s": med(ex_phase), "serial_PV_s": med(serial), "step_ms": 1000 * med(step),
                       "wall_s": med(wall), "n_wf": len(wall)}
        base = rows[1]
        for k, v in rows.items():
            v["step_slowdown_vs_k1"] = v["step_ms"] / base["step_ms"]
            # Amdahl-style prediction: serial part unchanged, executor phase = T1's phase * slowdown / k
            pred = base["serial_PV_s"] + base["exec_phase_s"] * v["step_slowdown_vs_k1"] / k
            v["pred_wall_ratio"] = pred / base["wall_s"]
            v["obs_wall_ratio"] = v["wall_s"] / base["wall_s"]
            v["ideal_wall_ratio_no_slowdown"] = (base["serial_PV_s"] + base["exec_phase_s"] / k) / base["wall_s"]
        out[point] = {"exec_tokens": exec_tok, "serial_share_T1": base["serial_PV_s"] / base["wall_s"],
                      "amdahl_limit_k_inf": base["serial_PV_s"] / base["wall_s"], "by_k": rows}
    return out


def loops() -> dict:
    out = {}
    for lab in ("T3n2u", "T3n3u"):
        for lay in ("P0", "P3"):
            per = defaultdict(lambda: defaultdict(list))
            for r in sorted(RAW.glob(f"main/B03_loop_{lab}_{lay}_s91*")):
                for q in ledger(r):
                    it = q.get("iteration") or 0
                    key = f"{q['role']}_it{it}"
                    per[key]["input"].append(q["input_tokens"])
                    per[key]["cached"].append(q["cached_tokens"])
                    per[key]["uncached"].append(q["input_tokens"] - q["cached_tokens"])
                    per[key]["e2e_s"].append(q["e2e_ms"] / 1000)
                    per[key]["ttft_ms"].append(q["ttft_ms"])
            out[f"{lab}_{lay}"] = {k: {m: med(v) for m, v in d.items()} for k, d in sorted(per.items())}
    return out


def natural() -> dict:
    gold = load_references(ROOT / "data/e1/references.jsonl")
    out = {}
    per_task = {}
    for r in sorted(RAW.glob("main/B05_nat_*")):
        lab = r.name.split("_")[2]
        nodes, task = defaultdict(dict), {}
        led = {q["request_id"]: q for q in ledger(r)}
        for m in map(json.loads, (r / "request_manifest.jsonl").read_text().splitlines()):
            q = led[m["request_id"]]
            nodes[m["workflow_id"]][m["node"]] = m["output_text"]
            task[m["workflow_id"]] = q["task_id"]
        walls = {w["workflow_id"]: w["wall_s"] for w in wf_rows(r)}
        outtok = {w["workflow_id"]: w["output_tokens"] for w in wf_rows(r)}
        dec = Counter()
        rev = Counter()
        agree = defaultdict(list)
        res = {}
        for wid, nd in nodes.items():
            g = gold[task[wid]]
            ans, _term = final_answer(nd)
            ok = score(g["domain"], ans, g["answer"])["correct"]
            res[task[wid]] = ok
            vers = sorted(n for n in nd if n.startswith("verifier"))
            ds = []
            for vn in vers:
                v, err = roles.parse("verifier", nd[vn])
                ds.append("invalid" if err else v["decision"])
            dec["/".join(ds)] += 1
            if lab == "T3n2":
                # did the first-round answer (pre-revision) score correctly?
                first = {"executor": nd.get("executor_it1", ""), "verifier": nd.get("verifier_it1", "")}
                a1, _ = roles.final_answer(first)
                ok1 = score(g["domain"], a1, g["answer"])["correct"]
                rev[f"round1_{'ok' if ok1 else 'wrong'}->final_{'ok' if ok else 'wrong'}"] += 1
            if lab == "T2k4r":
                cands = [nd[n] for n in sorted(nd) if n.startswith("executor_")]
                keys = []
                for c in cands:
                    p, err = roles.parse("executor", c)
                    keys.append(_key(p.get("answer", "")) if not err else None)
                top = Counter(k for k in keys if k is not None).most_common(1)
                n_agree = top[0][1] if top else 0
                agree[n_agree].append(ok)
        per_task[lab] = res
        out[lab] = {"verifier_decisions": dict(dec), "accuracy": sum(res.values()) / len(res),
                    "wall_s": {"p50": med(walls.values()), "p90": sorted(walls.values())[int(0.9 * len(walls))],
                               "max": max(walls.values())},
                    "output_tokens_med": med(outtok.values())}
        if rev:
            out[lab]["revision_outcomes"] = dict(rev)
        if agree:
            out[lab]["agreement_k4"] = {str(a): {"n": len(v), "acc": sum(v) / len(v)} for a, v in sorted(agree.items())}
    # pairwise agreement of correctness across topologies (same 120 tasks)
    labs = sorted(per_task)
    out["pairwise_correct_agreement"] = {f"{a}|{b}": sum(per_task[a][t] == per_task[b][t] for t in per_task[a])
                                         / len(per_task[a]) for i, a in enumerate(labs) for b in labs[i + 1:]}
    out["all_three_wrong"] = sum(not any(per_task[x][t] for x in labs) for t in per_task[labs[0]])
    return out


def pilot_vs_main() -> dict:
    b00 = json.loads((ROOT / "results/e1_6/tables/b00.json").read_text())
    main = json.loads((ROOT / "results/e1_6/tables/main.json").read_text())
    dec = {(d["point"], d["label"], d["layout"]): d["wall_ratio"]["mean"] for d in main["decomposition"]}
    return {"pilot_summary_keys": sorted(b00)[:40],
            "main": {f"{p}_{lab}_{lay}": round(v, 4) for (p, lab, lay), v in dec.items()}}


def spread() -> dict:
    out = {}
    for r in sorted(RAW.glob("main/B0[1-4]_*")):
        w = [x["wall_s"] for x in wf_rows(r)]
        out[r.name] = st.pstdev(w) / st.mean(w)
    v = list(out.values())
    return {"cv_wall_median": st.median(v), "cv_wall_max": max(v), "argmax": max(out, key=out.get)}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    res = {"note": "post-hoc, exploratory; no E1.6 verdict depends on this", "fanout": fanout(), "loops": loops(),
           "natural": natural(), "pilot_vs_main": pilot_vs_main(), "spread": spread()}
    (OUT / "e16_extras.json").write_text(json.dumps(res, indent=1, default=str) + "\n")
    print(json.dumps({k: res[k] for k in ("fanout", "natural", "spread")}, indent=1, default=str))


if __name__ == "__main__":
    main()
