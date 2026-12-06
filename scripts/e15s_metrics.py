"""E1.5s per-run metrics (pure post-processing; experimental_protocol.md section 3).

SLOs come from results/e1_5s/tables/b00.json (isolated baselines): per shape, 4 x median isolated latency; OUT-U
per workflow, 4 x the isolated latency predicted from realized output tokens; MIX-50's short class uses SHORT.
Latency is from arrival (admission queueing included). A workflow finishing after t0 + offered period + drain cap
is incomplete. Goodput = SLO-met workflows / offered period; attainment = SLO-met / offered.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TAB = ROOT / "results/e1_5s/tables"


def jl(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []


def q(xs: list[float], p: float) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    return s[min(len(s) - 1, round(p * (len(s) - 1)))]


def load_slo() -> dict:
    return json.loads((TAB / "b00.json").read_text())["slo"]


SLO_SHAPE = {"MIX-50": "W0"}


def slo_of(wf: dict, shape_name: str, slo: dict) -> float:
    if wf["cls"] == "short":
        return slo["SHORT"]["slo_s"]
    # A workflow's SLO is that of its own shape (workload_definitions §8). MIX-50's long class is exactly W0
    # (Shape(short_frac=0.5) with default long-class fields), so it uses W0's isolated SLO (E16-D13).
    s = slo[SLO_SHAPE.get(shape_name, shape_name)]
    if "fit" in s:  # hidden output lengths: per-workflow SLO from realized tokens
        a, b = s["fit"]
        return s["mult"] * (a + b * sum(wf["real_out"]))
    return s["slo_s"]


def shape_for(meta: dict, phase: int) -> str:
    return meta["schedule"][phase]["shape"]


def run_metrics(run: Path, slo: dict | None = None) -> dict:
    meta = json.loads((run / "meta.json").read_text())
    a = meta["args"]
    wfs = jl(run / "workflows.jsonl")
    led = jl(run / "request_ledger.jsonl")
    period = meta["schedule"][-1]["t1"]
    t0 = meta["summary"].get("t0", meta["t0"])
    cap_t = t0 + period + a["drain_cap"]
    out = {"run": run.name, "shape": a.get("shape"), "policy": a["policy"], "obs": a["obs"], "seed": a["seed"],
           "rate": a.get("rate"), "policy_args": a.get("policy_args"), "offered": len(wfs), "period_s": period}
    done = [w for w in wfs if w.get("status") == "completed" and w["t_end"] <= cap_t]
    lat = [w["latency_s"] for w in done]
    out |= {"completed": len(done), "throughput": len(done) / period, "lat_p50": q(lat, .5), "lat_p95": q(lat, .95),
            "lat_p99": q(lat, .99), "wait_p50": q([w["admit_wait_s"] for w in done], .5),
            "wait_p95": q([w["admit_wait_s"] for w in done], .95),
            "incomplete": sum(1 for w in wfs if w.get("status") == "incomplete_pending")}
    if slo is not None:
        good = [w for w in done if w["latency_s"] <= slo_of(w, shape_for(meta, w["phase"]), slo)]
        out |= {"good": len(good), "goodput": len(good) / period, "attainment": len(good) / max(1, len(wfs))}
        for cls in ("long", "short"):
            c = [w for w in wfs if w["cls"] == cls]
            if c:
                g = [w for w in good if w["cls"] == cls]
                cd = [w for w in done if w["cls"] == cls]
                out |= {f"{cls}_offered": len(c), f"{cls}_attainment": len(g) / len(c),
                        f"{cls}_completion": len(cd) / len(c), f"{cls}_p95": q([w["latency_s"] for w in cd], .95)}
    ok = [r for r in led if r["status"] == "ok"]
    out |= {"ttft_p50": q([r["ttft_ms"] for r in ok if r["ttft_ms"]], .5),
            "ttft_p95": q([r["ttft_ms"] for r in ok if r["ttft_ms"]], .95),
            "ttft_p99": q([r["ttft_ms"] for r in ok if r["ttft_ms"]], .99),
            "itl_p50": q([r["itl_p50_ms"] for r in ok if r.get("itl_p50_ms")], .5),
            "itl_p90": q([r["itl_p50_ms"] for r in ok if r.get("itl_p50_ms")], .9),
            "cached_frac": sum(r["cached_tokens"] or 0 for r in ok) / max(1, sum(r["input_tokens"] or 0 for r in ok)),
            "failed_requests": len(led) - len(ok),
            "uncached_prefill_tok_s": sum((r["input_tokens"] or 0) - (r["cached_tokens"] or 0) for r in ok) / period,
            "decode_tok_s": sum(r["output_tokens"] or 0 for r in ok) / period}
    st = jl(run / "sched_trace.jsonl")
    mid = [x for x in st if 60 <= x["t"] - t0 <= period]
    out |= {"inflight_mean": sum(x["running"] for x in mid) / len(mid) if mid else None,
            "inflight_max": max((x["running"] for x in st), default=None)}
    ms = [x for x in jl(run / "metrics_ts.jsonl") if 60 <= x["t"] - t0 <= period]
    kv = [x["vllm:kv_cache_usage_perc"] for x in ms if x.get("vllm:kv_cache_usage_perc") is not None]
    out |= {"kv_mean": sum(kv) / len(kv) if kv else None, "kv_peak": max(kv) if kv else None,
            "preemptions": (lambda d: d.get("vllm:num_preemptions_total"))(
                json.loads((run / "metrics_delta.json").read_text())["delta"]) if (run / "metrics_delta.json").exists()
            else None}
    gpu = (run / "gpu.csv")
    if gpu.exists():
        rows = [x.split(",") for x in gpu.read_text().splitlines()[1:] if x.count(",") >= 5]
        clk = [float(x[5]) for x in rows if x[5].strip().replace(".", "").isdigit()]
        tmp = [float(x[4]) for x in rows if x[4].strip().replace(".", "").isdigit()]
        out |= {"sm_clock_mean": sum(clk) / len(clk) if clk else None, "temp_max": max(tmp) if tmp else None}
    return out
