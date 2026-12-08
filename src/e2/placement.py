"""E2 static placements (docs/e2_experimental_protocol.md §3). Pure functions: (cell, placement) -> {node: gpu}.

Node names, in deterministic issue order:
  T1          planner, executor, verifier
  T2, MR      planner, executor_0 .. executor_{k-1}, verifier
  T3          planner, executor_it1, verifier_it1, ..., executor_itn, verifier_itn
  T4          planner, executor_it1_0 .. executor_it1_{k-1}, verifier_it1, ..., verifier_itn

  B1G1 / B1G2  every node on GPU 1 / GPU 2
  B2           round-robin over issue order, starting at GPU 1
  B3           serial chain (planner, verifiers, serial executors) on GPU 1; each parallel stage split over the two
               GPUs by LPT on declared output budgets (ties -> GPU 1); equal budgets -> contiguous halves
               (branches 0 .. ceil(k/2)-1 on GPU 1)
"""

from __future__ import annotations

PLACEMENTS = ("B1G1", "B1G2", "B2", "B3")
TOPOLOGIES = ("T1", "T2", "T3", "T4", "MR")


def issue_order(topo: str, k: int = 1, n: int = 1) -> list[str]:
    if topo == "T1":
        return ["planner", "executor", "verifier"]
    if topo in ("T2", "MR"):
        return ["planner", *[f"executor_{i}" for i in range(k)], "verifier"]
    if topo == "T3":
        return ["planner", *[x for r in range(1, n + 1) for x in (f"executor_it{r}", f"verifier_it{r}")]]
    if topo == "T4":
        out = ["planner"]
        for r in range(1, n + 1):
            out += [f"executor_it{r}_{i}" for i in range(k)] + [f"verifier_it{r}"]
        return out
    raise ValueError(topo)


def split_stage(budgets: list[int | None]) -> list[int]:
    """GPU per branch for one parallel stage under B3."""
    k = len(budgets)
    if len(set(budgets)) <= 1:  # equal (or unknown, natural) budgets: contiguous halves
        h = (k + 1) // 2
        return [1 if i < h else 2 for i in range(k)]
    load, asg = {1: 0, 2: 0}, [0] * k
    for i in sorted(range(k), key=lambda j: (-(budgets[j] or 0), j)):  # LPT, stable on branch index
        g = 1 if load[1] <= load[2] else 2
        asg[i] = g
        load[g] += budgets[i] or 0
    return asg


def assign(topo: str, placement: str, k: int = 1, n: int = 1, budgets: list[int | None] | None = None
           ) -> dict[str, int]:
    """budgets: executor output budgets in issue order (T2/MR: k; T4: k*n; T1/T3: ignored)."""
    if placement not in PLACEMENTS:
        raise ValueError(placement)
    order = issue_order(topo, k, n)
    if placement in ("B1G1", "B1G2"):
        g = 1 if placement == "B1G1" else 2
        return dict.fromkeys(order, g)
    if placement == "B2":
        return {node: 1 + (i % 2) for i, node in enumerate(order)}
    out = dict.fromkeys(order, 1)  # B3
    if topo in ("T2", "MR"):
        b = budgets or [None] * k
        for i, g in enumerate(split_stage(list(b[:k]))):
            out[f"executor_{i}"] = g
    elif topo == "T4":
        b = budgets or [None] * (k * n)
        for r in range(1, n + 1):
            for i, g in enumerate(split_stage(list(b[(r - 1) * k:r * k]))):
                out[f"executor_it{r}_{i}"] = g
    return out
