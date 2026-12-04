"""Statistics for B09 (authorization section 15).

Units of replication:
  performance  - one value per independent run (repetition); requests inside one shared-cache run are NOT
                 independent. CIs come from a percentile bootstrap over runs; with n=3 runs the CI is wide and is
                 reported as such (plus min/max), never replaced by a request-level CI.
  correctness  - task-paired comparisons between two conditions: exact McNemar test on discordant pairs and a
                 paired bootstrap CI of the accuracy difference.
"""

from __future__ import annotations

import math
import random
from collections.abc import Sequence


def pct(xs: Sequence[float], q: float) -> float | None:
    """Linear-interpolated percentile (q in [0, 100]); None for empty input."""
    v = sorted(x for x in xs if x is not None)
    if not v:
        return None
    k = (len(v) - 1) * q / 100
    lo, hi = math.floor(k), math.ceil(k)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def summary(xs: Sequence[float]) -> dict:
    v = [x for x in xs if x is not None]
    if not v:
        return {"n": 0, "mean": None, "p50": None, "p95": None, "p99": None}
    return {"n": len(v), "mean": sum(v) / len(v), "p50": pct(v, 50), "p95": pct(v, 95), "p99": pct(v, 99)}


def bootstrap_ci(values: Sequence[float], stat=None, n_boot: int = 10_000, alpha: float = 0.05,
                 seed: int = 20261204) -> tuple[float | None, float | None, float | None]:
    """(point, lo, hi) percentile bootstrap of `stat` (default mean) over the given replicate values."""
    v = [x for x in values if x is not None]
    if not v:
        return None, None, None
    stat = stat or (lambda s: sum(s) / len(s))
    point = stat(v)
    if len(v) == 1:
        return point, None, None
    rnd = random.Random(seed)
    boots = sorted(stat([v[rnd.randrange(len(v))] for _ in v]) for _ in range(n_boot))
    return point, boots[int(n_boot * alpha / 2)], boots[int(n_boot * (1 - alpha / 2)) - 1]


def diff_ci(a: Sequence[float], b: Sequence[float], n_boot: int = 10_000, seed: int = 20261204) -> dict:
    """Unpaired run-level comparison: mean(b) - mean(a), bootstrap CI resampling runs within each condition."""
    a, b = [x for x in a if x is not None], [x for x in b if x is not None]
    if not a or not b:
        return {"diff": None, "lo": None, "hi": None, "ratio": None}
    rnd = random.Random(seed)
    m = lambda s: sum(s) / len(s)
    boots = sorted(m([b[rnd.randrange(len(b))] for _ in b]) - m([a[rnd.randrange(len(a))] for _ in a])
                   for _ in range(n_boot))
    return {"diff": m(b) - m(a), "lo": boots[int(n_boot * 0.025)], "hi": boots[int(n_boot * 0.975) - 1],
            "ratio": m(b) / m(a) if m(a) else None, "n_a": len(a), "n_b": len(b)}


def mcnemar_exact(a_correct: dict[str, bool], b_correct: dict[str, bool]) -> dict:
    """Exact two-sided McNemar test over tasks present in both conditions."""
    common = sorted(set(a_correct) & set(b_correct))
    n01 = sum(1 for t in common if not a_correct[t] and b_correct[t])  # b fixes
    n10 = sum(1 for t in common if a_correct[t] and not b_correct[t])  # b breaks
    n = n01 + n10
    if n == 0:
        p = 1.0
    else:
        k = min(n01, n10)
        p = min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2**n)
    acc_a = sum(a_correct[t] for t in common) / len(common) if common else None
    acc_b = sum(b_correct[t] for t in common) / len(common) if common else None
    return {"n_tasks": len(common), "acc_a": acc_a, "acc_b": acc_b, "b_fixes": n01, "b_breaks": n10, "p_value": p}


def paired_acc_diff_ci(a_correct: dict[str, bool], b_correct: dict[str, bool], n_boot: int = 10_000,
                       seed: int = 20261204) -> tuple[float | None, float | None, float | None]:
    common = sorted(set(a_correct) & set(b_correct))
    d = [float(b_correct[t]) - float(a_correct[t]) for t in common]
    return bootstrap_ci(d, n_boot=n_boot, seed=seed)
