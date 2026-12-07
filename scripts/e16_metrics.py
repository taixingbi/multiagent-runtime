"""E1.6 per-run and per-workflow metrics (topology_design.md "Derived metrics"; experimental_protocol.md 5, 7).

run_metrics(run_dir, cost=None) -> {"run": ..., "workflows": [...], "summary": {...}}

Per workflow:
  wall_s, critical_path_s, orchestration_s, busy_s, n_calls, depth, peak_inflight      (topology.py)
  input / output / cached / uncached-prefill tokens; cached_frac = cached / input
  phases: planner_s, exec_phase_s (first executor start -> last executor end), verify_s (sum of verifier calls)
  eff_decode_batch : time-weighted mean number of this workflow's requests in decode (t_first..t_end), over the time
                     at least one decodes
  decode_tok_s     : output tokens / wall
  gpu_util_mean, gpu_busy_s (integral of utilization.gpu over the workflow), energy_j (integral of power.draw;
                   descriptive efficiency, added T16-D13 before B01 data), kv_peak (polled gauge), kv_bound
                   (max over time of sum(input + generated-so-far upper bound) of overlapping requests / pool)
  serial_equiv_s   : demand in seconds under the frozen per-request cost model (T16-D09):
                     sum over requests of a + b * uncached_prefill + c * output, i.e. the time the same work would
                     take run one call at a time. structure_ratio = wall / serial_equiv.
"""

from __future__ import annotations

import itertools
import json
import statistics as st
from datetime import datetime
from pathlib import Path

POOL_TOKENS = 74_592  # 4,662 blocks x 16 (S-orig)


def jl(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []


def gpu_rows(run: Path) -> list[tuple[float, float, float]]:
    p = run / "gpu.csv"
    if not p.exists():
        return []
    out = []
    for line in p.read_text().splitlines()[1:]:
        f = [x.strip() for x in line.split(",")]
        try:
            t = datetime.strptime(f[0], "%Y/%m/%d %H:%M:%S.%f").timestamp()  # node-local clock = client clock
            out.append((t, float(f[1]), float(f[3])))  # (time, utilization %, power W)
        except (ValueError, IndexError):
            continue
    return out


def _overlap_count(intervals: list[tuple[float, float]]) -> tuple[float, float]:
    """(integral of concurrent count, time with >= 1 active)."""
    ev = sorted([(a, 1) for a, b in intervals if b > a] + [(b, -1) for a, b in intervals if b > a])
    area = busy = 0.0
    cur, last = 0, None
    for t, d in ev:
        if last is not None and cur > 0:
            area += cur * (t - last)
            busy += t - last
        cur += d
        last = t
    return area, busy


def request_cost(r: dict, cost: dict) -> float:
    unc = (r["input_tokens"] or 0) - (r["cached_tokens"] or 0)
    return cost["a"] + cost["b"] * unc + cost["c"] * (r["output_tokens"] or 0)


def workflow_metrics(w: dict, reqs: list[dict], gpu: list, kv: list, cost: dict | None) -> dict:
    t0, t1 = w["t_start"], w["t_end"]
    dec = [(r["t_first"] or r["t_end"], r["t_end"]) for r in reqs]
    area, busy = _overlap_count(dec)
    ex = [r for r in reqs if r["role"] == "executor"]
    g = [x for x in gpu if t0 <= x[0] <= t1]
    gpu_busy = sum(a[1] / 100 * (b[0] - a[0]) for a, b in itertools.pairwise(g)) if len(g) > 1 else None
    energy = sum(a[2] * (b[0] - a[0]) for a, b in itertools.pairwise(g)) if len(g) > 1 else None
    kvw = [x["vllm:kv_cache_usage_perc"] for x in kv if t0 <= x["t"] <= t1 and x.get("vllm:kv_cache_usage_perc") is not None]
    # ledger upper bound on KV: at each request start, sum of (input + max output) of requests overlapping it
    bound = max((sum((q["input_tokens"] or 0) + (q["output_tokens"] or 0) for q in reqs
                     if q["t_start"] <= r["t_start"] < q["t_end"]) for r in reqs), default=0) / POOL_TOKENS
    m = {k: w[k] for k in ("workflow_id", "task_id", "topology", "k", "n", "context", "layout", "wall_s",
                           "critical_path_s", "orchestration_s", "busy_s", "n_calls", "depth", "peak_inflight",
                           "input_tokens", "output_tokens", "cached_tokens", "status")}
    m |= {"uncached_tokens": w["input_tokens"] - w["cached_tokens"],
          "cached_frac": w["cached_tokens"] / w["input_tokens"] if w["input_tokens"] else None,
          "planner_s": sum(r["t_end"] - r["t_start"] for r in reqs if r["role"] == "planner"),
          "exec_phase_s": (max(r["t_end"] for r in ex) - min(r["t_start"] for r in ex)) if ex else 0.0,
          "verify_s": sum(r["t_end"] - r["t_start"] for r in reqs if r["role"] == "verifier"),
          "eff_decode_batch": area / busy if busy else None, "decode_tok_s": w["output_tokens"] / w["wall_s"],
          "gpu_util_mean": st.mean(x[1] for x in g) if g else None, "gpu_busy_s": gpu_busy,
          "energy_j": energy, "power_w_mean": st.mean(x[2] for x in g) if g else None,
          "kv_peak": max(kvw) if kvw else None, "kv_bound": bound,
          "ttft_ms_mean": st.mean(r["ttft_ms"] for r in reqs if r["ttft_ms"] is not None) if reqs else None}
    if cost:
        se = sum(request_cost(r, cost) for r in reqs)
        m |= {"serial_equiv_s": se, "structure_ratio": w["wall_s"] / se if se else None}
    return m


def run_metrics(run: Path, cost: dict | None = None) -> dict:
    wfs = jl(run / "workflows.jsonl")
    led = jl(run / "request_ledger.jsonl")
    by: dict[str, list] = {}
    for r in led:
        by.setdefault(r["workflow_id"], []).append(r)
    gpu = gpu_rows(run)
    kv = jl(run / "metrics_ts.jsonl")
    rows = [workflow_metrics(w, by.get(w["workflow_id"], []), gpu, kv, cost) for w in wfs]
    meta = json.loads((run / "meta.json").read_text()) if (run / "meta.json").exists() else {}

    def agg(k, f=st.median):
        v = [r[k] for r in rows if r.get(k) is not None]
        return f(v) if v else None

    summ = {"run": run.name, "label": meta.get("label"), "layout": (meta.get("args") or {}).get("layout"),
            "seed": (meta.get("args") or {}).get("seed"), "n_wf": len(rows),
            "failed": sum(r["status"] != "ok" for r in rows) + len(meta.get("failed_workflows") or []),
            **{f"{k}_med": agg(k) for k in ("wall_s", "critical_path_s", "orchestration_s", "busy_s",
                                           "eff_decode_batch", "decode_tok_s", "gpu_util_mean", "gpu_busy_s",
                                           "cached_frac", "input_tokens", "uncached_tokens", "output_tokens",
                                           "n_calls", "depth", "peak_inflight", "planner_s", "exec_phase_s",
                                           "verify_s", "serial_equiv_s", "structure_ratio", "ttft_ms_mean",
                                           "energy_j", "power_w_mean")},
            "wall_s_p90": (sorted(r["wall_s"] for r in rows)[int(0.9 * (len(rows) - 1))] if rows else None),
            "kv_peak_max": agg("kv_peak", max), "kv_bound_max": agg("kv_bound", max),
            "run_wall_s": meta.get("wall_s")}
    return {"summary": summ, "workflows": rows}


def fit_cost(ledgers: list[list[dict]]) -> dict:
    """Least squares e2e_s = a + b * uncached + c * output over requests that ran alone (inflight_at_start == 1
    and no other request of the workflow overlapping). Returns {"a", "b", "c", "n", "r2"}."""
    X, y = [], []
    for led in ledgers:
        by: dict[str, list] = {}
        for r in led:
            by.setdefault(r["workflow_id"], []).append(r)
        for rs in by.values():
            for r in rs:
                if r["status"] != "ok" or any(q is not r and q["t_start"] < r["t_end"] and r["t_start"] < q["t_end"]
                                              for q in rs):
                    continue
                X.append((1.0, (r["input_tokens"] or 0) - (r["cached_tokens"] or 0), r["output_tokens"] or 0))
                y.append(r["t_end"] - r["t_start"])
    if len(y) < 10:
        return {"a": None, "b": None, "c": None, "n": len(y), "r2": None, "error": "too few isolated requests"}
    s = [[sum(x[i] * x[j] for x in X) for j in range(3)] for i in range(3)]  # normal equations
    t = [sum(x[i] * v for x, v in zip(X, y, strict=True)) for i in range(3)]
    try:
        a = _solve3(s, t)
    except ZeroDivisionError:
        return {"a": None, "b": None, "c": None, "n": len(y), "r2": None, "error": "singular design"}
    pred = [a[0] + a[1] * x[1] + a[2] * x[2] for x in X]
    my = st.mean(y)
    r2 = 1 - sum((p - v) ** 2 for p, v in zip(pred, y)) / sum((v - my) ** 2 for v in y)
    return {"a": a[0], "b": a[1], "c": a[2], "n": len(y), "r2": r2}


def _solve3(m: list[list[float]], v: list[float]) -> list[float]:
    m = [row[:] + [v[i]] for i, row in enumerate(m)]
    for c in range(3):
        p = max(range(c, 3), key=lambda r: abs(m[r][c]))
        m[c], m[p] = m[p], m[c]
        for r in range(3):
            if r != c:
                f = m[r][c] / m[c][c]
                m[r] = [x - f * y for x, y in zip(m[r], m[c])]
    return [m[i][3] / m[i][i] for i in range(3)]
