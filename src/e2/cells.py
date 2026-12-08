"""E2 experimental matrix (docs/e2_experimental_protocol.md §5; Amendment 1). One Cell = one workload; each listed
placement runs every task of every seed of the cell, in a rotated order per task.

Shared-prefix length is set by synthetic document words (4 documents), calibrated with /tokenize on node-1
(2026-12-08): 200 words -> 287 tokens (L short), 800 -> 1,034 (L medium), 1,600 -> 2,043 (L long).
Map-reduce slices: 2,000 words -> 2,526 tokens.
"""

from __future__ import annotations

from dataclasses import dataclass

L_SHORT, L_MED, L_LONG = 200, 800, 1600  # document words
SLICE_WORDS = 2000
SEEDS = (2101, 2102)
N_TASKS = 6


@dataclass(frozen=True)
class Cell:
    name: str
    block: str
    topo: str  # T1 T2 T3 T4 MR
    placements: tuple[str, ...]
    E: tuple[int, ...] = ()  # executor budgets in issue order (T1: 1; T2/MR: k; T3: n; T4: k*n); () = natural
    k: int = 1
    n: int = 1
    P: int | None = 128
    V: int | None = 64  # per verifier call
    doc_words: int = L_MED
    unique_words: int = 0  # MR: per-branch document slice
    warm: str = "none"  # none | both | g1
    natural: bool = False
    seeds: tuple[int, ...] = SEEDS
    n_tasks: int = N_TASKS

    @property
    def fixed(self) -> bool:
        return not self.natural


def _c(name, block, topo, pl, **kw) -> Cell:
    return Cell(name, block, topo, tuple(pl), **kw)


B123 = ("B1G1", "B2", "B3")
CELLS: list[Cell] = [
    # M1 topology x placement (L medium)
    _c("T1_light", "M1", "T1", ("B1G1", "B1G2", "B2"), E=(256,)),
    _c("T2k2_heavy", "M1", "T2", B123, k=2, E=(512,) * 2),
    _c("T2k4_heavy", "M1", "T2", (*B123, "B1G2"), k=4, E=(256,) * 4),
    _c("T2k8_heavy", "M1", "T2", B123, k=8, E=(128,) * 8),
    _c("T2k4_light", "M1", "T2", B123, k=4, E=(64,) * 4),
    _c("T3n4_light", "M1", "T3", ("B1G1", "B2"), n=4, E=(128,) * 4),
    _c("T4k4n2_heavy", "M1", "T4", B123, k=4, n=2, E=(128,) * 8),
    # M2 shared-prefix length
    _c("T2k4_heavy_L256", "M2", "T2", B123, k=4, E=(256,) * 4, doc_words=L_SHORT),
    _c("T2k4_heavy_L2048", "M2", "T2", B123, k=4, E=(256,) * 4, doc_words=L_LONG),
    _c("T1_light_L2048", "M2", "T1", ("B1G1", "B2"), E=(256,), doc_words=L_LONG),
    # M3 imbalance and straggler
    _c("T2k4_skewed", "M3", "T2", B123, k=4, E=(448, 320, 192, 64)),
    _c("T2k4_straggler", "M3", "T2", B123, k=4, E=(768, 96, 96, 96)),
    # M4 prefill-heavy decomposition (map-reduce) and wide fan-out
    _c("MRk4_prefill", "M4", "MR", B123, k=4, E=(64,) * 4, doc_words=L_SHORT, unique_words=SLICE_WORDS),
    _c("MRk8_prefill", "M4", "MR", B123, k=8, E=(64,) * 8, doc_words=L_SHORT, unique_words=SLICE_WORDS),
    _c("T2k16_light", "M4", "T2", ("B1G1", "B3"), k=16, E=(64,) * 16),
    # M5 cold / warm (warm = the planner prompt, i.e. system + shared documents + planner template, pre-filled)
    _c("T2k4_heavy_L2048_warmboth", "M5", "T2", B123, k=4, E=(256,) * 4, doc_words=L_LONG, warm="both"),
    _c("T2k4_heavy_L2048_warmG1", "M5", "T2", ("B2", "B3"), k=4, E=(256,) * 4, doc_words=L_LONG, warm="g1"),
    _c("T1_light_L2048_warmG1", "M5", "T1", ("B1G1", "B2"), E=(256,), doc_words=L_LONG, warm="g1"),
    # M6 natural task decomposition: HotpotQA, each executor assigned a different evidence partition
    _c("T2k4p_natural", "M6", "T2", B123, k=4, natural=True, P=None, V=None, seeds=(0,), n_tasks=24),
]
BY_NAME = {c.name: c for c in CELLS}
BLOCKS = ("M1", "M2", "M3", "M4", "M5", "M6")


def validate() -> None:
    for c in CELLS:
        need = {"T1": 1, "T2": c.k, "MR": c.k, "T3": c.n, "T4": c.k * c.n}[c.topo]
        assert c.natural or len(c.E) == need, c.name
        assert c.natural == (not c.E), c.name
