"""E1.5s workloads (docs/e1_5s/workload_definitions.md): per-workflow shapes, phased schedules, deterministic traces.

A *shape* fixes what one workflow looks like (document size, per-stage output caps, hidden realized output lengths,
cross-workflow sharing, independent stages, short-class mix). A *schedule* is a list of segments over the offered
period; each segment has a shape (or a linear ramp between two shapes), a mean rate and an arrival process.

The trace (arrival times and every per-workflow parameter) is a pure function of (schedule, seed), so every
controller sees the identical offered workload. Phase ids and transition times stay in the trace and are never
given to a controller (controller_design.md section 5).
"""

from __future__ import annotations

import hashlib
import json
import math
import random
from dataclasses import asdict, dataclass, replace

from e1.tasks import synthetic_document, synthetic_task

N_STAGES = 3
SHARE_DOCS = 10  # documents per task for shared shapes (so 0.5 / 0.9 map to 5 / 9 shared documents)


@dataclass(frozen=True)
class Shape:
    doc_words: int = 1200
    out: int = 64  # declared per-stage output cap; also the realized length unless `hidden_out` is set
    hidden_out: tuple[int, int] | None = None  # realized per-stage length ~ log-uniform [lo, hi], hidden
    share: float | None = None  # fraction of documents drawn from a run-wide common pool (prefix-shared)
    independent: bool = False  # WL-I: three independent requests per workflow (no prefix chain)
    short_frac: float = 0.0
    short_words: int = 300
    short_out: int = 64


SHAPES: dict[str, Shape] = {
    "W0": Shape(),
    "IN-S": Shape(doc_words=600),
    "IN-L": Shape(doc_words=2400),
    "OUT-M": Shape(out=256),
    "OUT-L": Shape(out=512),
    "EQ-P": Shape(doc_words=2400, out=16),
    "EQ-D": Shape(doc_words=600, out=384),
    "OUT-U": Shape(out=512, hidden_out=(32, 512)),
    "SH-50": Shape(share=0.5),
    "SH-90": Shape(share=0.9),
    "NR": Shape(independent=True),
    "MIX-50": Shape(short_frac=0.5),
    "SHORT": Shape(doc_words=300),  # isolated reference for MIX-50's short class
    "W-DEV": Shape(doc_words=1800, out=128, short_frac=0.25),  # development only, never evaluated
}


def shape(name: str) -> Shape:
    return SHAPES[name]


def interp(a: Shape, b: Shape, u: float) -> Shape:
    """Gradual drift: numeric fields interpolate linearly; categorical fields switch at u = 0.5."""
    lin = lambda x, y: round(x + u * (y - x))
    pick = b if u >= 0.5 else a
    return replace(pick, doc_words=lin(a.doc_words, b.doc_words), out=lin(a.out, b.out),
                   short_frac=a.short_frac + u * (b.short_frac - a.short_frac))


# --- schedules -----------------------------------------------------------------------------------------------------
# segment: {"t0", "t1", "shape": name, "rate": wf/s, ["burst": [cycle_s, on_s, k]], ["to": name, "rate_to": r]}
#   burst: on/off MMPP with the segment's mean rate: k * rate for on_s seconds of every cycle_s, the rest at the
#   rate that preserves the mean (k * on_s / cycle_s must be <= 1).
#   to/rate_to: linear ramp from shape/rate at t0 to to/rate_to at t1.


def stationary(name: str, rate: float, duration: float, burst: list[float] | None = None) -> list[dict]:
    seg = {"t0": 0.0, "t1": float(duration), "shape": name, "rate": float(rate)}
    if burst:
        seg["burst"] = list(burst)
    return [seg]


def rate_at(seg: dict, t: float) -> float:
    if "to" in seg:
        u = (t - seg["t0"]) / (seg["t1"] - seg["t0"])
        return seg["rate"] + u * (seg.get("rate_to", seg["rate"]) - seg["rate"])
    if "burst" in seg:
        cyc, on, k = seg["burst"]
        p = on / cyc
        if k * p > 1 + 1e-9:
            raise ValueError("burst would need a negative off-rate")
        return seg["rate"] * (k if ((t - seg["t0"]) % cyc) < on else (1 - k * p) / (1 - p))
    return seg["rate"]


def shape_at(seg: dict, t: float) -> Shape:
    if "to" in seg:
        return interp(SHAPES[seg["shape"]], SHAPES[seg["to"]], (t - seg["t0"]) / (seg["t1"] - seg["t0"]))
    return SHAPES[seg["shape"]]


def validate(schedule: list[dict]) -> None:
    assert schedule and schedule[0]["t0"] == 0, "schedule must start at 0"
    for a, b in zip(schedule, schedule[1:], strict=False):
        assert a["t1"] == b["t0"], "segments must be contiguous"
    for s in schedule:
        assert s["t1"] > s["t0"] and s["rate"] > 0 and s["shape"] in SHAPES and s.get("to", "W0") in SHAPES


def trace(schedule: list[dict], seed: int) -> list[dict]:
    """Non-homogeneous Poisson arrivals by thinning, plus every per-workflow draw. Deterministic in (schedule, seed)."""
    validate(schedule)
    rng = random.Random(seed * 7919 + 16)
    lam_max = max(max(rate_at(s, t) for t in _probe(s)) for s in schedule)
    out, t, end = [], 0.0, schedule[-1]["t1"]
    while True:
        t += rng.expovariate(lam_max)
        if t >= end:
            break
        k = next(i for i, s in enumerate(schedule) if s["t0"] <= t < s["t1"])
        seg = schedule[k]
        accept = rng.random() < rate_at(seg, t) / lam_max
        sh = shape_at(seg, t)
        cls = "short" if rng.random() < sh.short_frac else "long"
        real = [_draw_out(rng, sh) for _ in range(N_STAGES)]  # drawn for every candidate: stable under thinning
        if not accept:
            continue
        words = sh.short_words if cls == "short" else sh.doc_words
        out_cap = sh.short_out if cls == "short" else sh.out
        if sh.hidden_out is None or cls == "short":
            real = [out_cap] * N_STAGES
        out.append({"i": len(out), "t": round(t, 6), "phase": k, "cls": cls, "doc_words": words, "out": out_cap,
                    "real_out": real, "share": sh.share, "independent": sh.independent})
    return out


def _probe(seg: dict) -> list[float]:
    if "burst" in seg:
        return [seg["t0"], seg["t0"] + seg["burst"][1] / 2]
    return [seg["t0"], seg["t1"] - 1e-9]


def _draw_out(rng: random.Random, sh: Shape) -> int:
    lo, hi = sh.hidden_out or (sh.out, sh.out)
    return lo if lo == hi else int(round(math.exp(rng.uniform(math.log(lo), math.log(hi)))))


def trace_sha(tr: list[dict]) -> str:
    return hashlib.sha256(json.dumps(tr, sort_keys=True).encode()).hexdigest()[:16]


# --- tasks ---------------------------------------------------------------------------------------------------------


def tasks_for(seed: int, wf: dict) -> list[dict]:
    """Deterministic synthetic tasks for one trace entry: one task (chain) or three (independent stages).
    Shared shapes draw `round(share * 10)` documents from a run-wide common pool, placed first (a token prefix)."""
    base = seed * 1_000_000 + wf["i"] * 3
    if wf["independent"]:
        return [synthetic_task(wf["doc_words"], base + s) for s in range(N_STAGES)]
    if wf["share"]:
        k = round(wf["share"] * SHARE_DOCS)
        common = [900_000 + seed * 100 + j for j in range(k)]
        own = [seed * 100_000 + wf["i"] * 10 + j for j in range(SHARE_DOCS - k)]
        t = synthetic_task(wf["doc_words"], base, doc_seeds=common + own)
        per = wf["doc_words"] // SHARE_DOCS  # synthetic_task's per-document size
        parts = [f"[{j + 1}] " + synthetic_document(per, s, f"Document {s}") for j, s in enumerate(common)]
        t["shared_doc_ids"], t["shared_chars"] = common, len("\n\n".join(parts))
        assert t["documents"].startswith("\n\n".join(parts))
        return [t]
    return [synthetic_task(wf["doc_words"], base)]


def shapes_table() -> dict:
    return {k: asdict(v) for k, v in SHAPES.items()}
