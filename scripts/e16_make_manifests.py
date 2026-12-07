"""Generate the frozen E1.6 manifests (configs/e1_6/*.json + manifest_index.json). Deterministic.

Each manifest: {"block", "stage", "server", "runs": [{"name", **e16_run args}], "note"}. B00 (validation + pilot)
and X01 (exploratory T4 hybrid pilot) are fixed by the protocol. B01-B05 are generated only after the G-E1.6-P1
gate has written results/e1_6/tables/freeze.json (work points from the pilot rules, experimental_protocol.md 3).
Once frozen (listed in manifest_index.json), a manifest is never edited; P4 of preflight checks regeneration is
byte-identical.

  uv run python scripts/e16_make_manifests.py
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXP = ROOT / "configs/e1_6"
TAB = ROOT / "results/e1_6/tables"
SERVER = "S-orig"
HEAVY = "128,1024,64"  # D-heavy (P, E, V) workflow totals; E may be lowered by the pilot rule
LIGHT = "128,256,64"
LOOP_OUT = "128,256,64"  # per round, unmatched (B03); E may be lowered by the length rule
DOC, LOOP_DOC = 800, 600  # D-heavy docs lowered from 1,200 (T16-D11: matched T3n3 exceeded 4,096)
MAIN_SEEDS = (911, 912, 913)
N_WF = 20


def run(name: str, topology: str, seed: int, n_wf: int, out: str | None, **kw) -> dict:
    r = {"name": name, "stage": kw.pop("stage"), "seed": seed, "topology": topology, "n_wf": n_wf}
    if out is not None:
        r["out"] = out
    r.update({k: v for k, v in kw.items() if v not in (None, False)})
    return r


LABEL = re.compile(r"^(T[1-4])(?:k(\d+))?(?:n(\d+))?([pru]*)$")


def cond(label: str) -> dict:
    """Topology arguments from a label: T1, T2k4, T2k4p (partition), T2k4r (redundant), T3n2, T3n2u (unmatched),
    T4k2n2."""
    m = LABEL.match(label)
    if not m:
        raise ValueError(label)
    topo, k, n, flags = m.groups()
    a: dict = {"topology": topo}
    if k:
        a["k"] = int(k)
    if n:
        a["n"] = int(n)
    if "p" in flags:
        a["context"] = "partition"
    if "r" in flags:
        a["mode"] = "redundant"
    if "u" in flags:
        a["unmatched"] = True
    return a


def b00() -> dict:
    s, runs = "pilot", []
    for lab in ("T1", "T2k4", "T2k4p", "T3n2"):
        runs.append(run(f"B00_V_{lab}_s900", seed=900, n_wf=3, out=HEAVY, doc_words=DOC, stage=s, **cond(lab)))
    runs.append(run("B00_V_T1_nosamp_s900", "T1", 900, 5, HEAVY, doc_words=DOC, stage=s, no_samplers=True))
    runs.append(run("B00_V_T1_samp_s900", "T1", 900, 5, HEAVY, doc_words=DOC, stage=s))
    for lay in ("P3", "P0"):
        runs.append(run(f"B00_V_T3n3u_{lay}_s900", seed=900, n_wf=3, out=LOOP_OUT, doc_words=LOOP_DOC, layout=lay,
                        stage=s, **cond("T3n3u")))
    for lab in ("T1", "T2k2", "T2k4", "T2k8", "T3n2", "T3n3"):
        runs.append(run(f"B00_P_heavy_{lab}_s901", seed=901, n_wf=10, out=HEAVY, doc_words=DOC, stage=s, **cond(lab)))
    for lab in ("T1", "T2k4"):
        runs.append(run(f"B00_P_light_{lab}_s901", seed=901, n_wf=10, out=LIGHT, doc_words=DOC, stage=s, **cond(lab)))
    for lab in ("T1", "T2k4r", "T3n2"):
        extra = {"exec_temp": 0.7} if lab.endswith("r") else {}
        runs.append(run(f"B00_P_nat_{lab}_s901", seed=901, n_wf=0, out=None, tasks="real", per_domain=5, stage=s,
                        **cond(lab), **extra))
    return {"block": "B00", "stage": s, "server": SERVER, "runs": runs,
            "note": "validation V (seed 900) + pilot P (seed 901); pilot data never pooled with B01-B05"}


def x01() -> dict:
    s = "explore"
    runs = [run(f"X01_{lab}_s902", seed=902, n_wf=10, out=HEAVY, doc_words=DOC, stage=s, **cond(lab))
            for lab in ("T1", "T2k4", "T3n2", "T4k2n2", "T4k4n2")]
    runs.append(run("X01_T4k2n2_P0_s902", seed=902, n_wf=10, out=HEAVY, doc_words=DOC, layout="P0", stage=s,
                    **cond("T4k2n2")))
    return {"block": "X01", "stage": s, "server": SERVER, "runs": runs,
            "note": "exploratory T4 hybrid pilot (owner 2026-12-07), separate from the frozen confirmatory matrix"}


def _rot(conds: list, i: int) -> list:
    return conds[i % len(conds):] + conds[: i % len(conds)]


def main_blocks(fz: dict) -> dict:
    heavy = f"128,{fz['E_heavy']},64"
    loop = f"128,{fz['E_loop']},64"
    s = "main"
    spec = {
        "B01": [(lab, heavy, DOC, "P3") for lab in ("T1", "T2k2", "T2k4", "T3n2", "T3n3")],
        "B02": ([("T2k8", heavy, DOC, "P3")] if fz["keep_k8"] else [])
        + [(lab, LIGHT, DOC, "P3") for lab in ("T1", "T2k2", "T2k4") + (("T2k8",) if fz["keep_k8"] else ())],
        "B03": [(f"T3n{n}u" if n > 1 else "T1", loop, LOOP_DOC, lay) for n in (1, 2, 3) for lay in ("P0", "P3")],
        "B04": [("T2k4p", heavy, DOC, "P3"), ("T2k4", heavy, DOC, "P0"), ("T2k4", heavy, DOC, "P2"),
                ("T3n2", heavy, DOC, "P0"), ("T3n2", heavy, DOC, "P2")],
    }
    out = {}
    for blk, conds in spec.items():
        runs = []
        for i, seed in enumerate(MAIN_SEEDS):
            for lab, o, doc, lay in _rot(conds, i):
                pt = "loop" if doc == LOOP_DOC else ("light" if o == LIGHT else "heavy")  # doc first: loop out == LIGHT
                runs.append(run(f"{blk}_{pt}_{lab}_{lay}_s{seed}", seed=seed, n_wf=N_WF, out=o, doc_words=doc,
                                layout=lay, stage=s, **cond(lab)))
        out[blk] = {"block": blk, "stage": s, "server": SERVER, "runs": runs,
                    "note": "frozen after G-E1.6-P1 from tables/freeze.json; seed-major, condition order rotated"}
    if fz.get("b05"):
        runs = []
        for lab in ("T1", "T2k4r", "T3n2"):
            extra = {"exec_temp": 0.7} if lab.endswith("r") else {}
            runs.append(run(f"B05_nat_{lab}_s911", seed=911, n_wf=0, out=None, tasks="real", stage=s, **cond(lab),
                            **extra))
        out["B05"] = {"block": "B05", "stage": s, "server": SERVER, "runs": runs,
                      "note": "natural regime, 120 real tasks; quality protocol frozen in tables/freeze.json"}
    return out


def manifests() -> dict:
    out = {"B00": b00(), "X01": x01()}
    fz = TAB / "freeze.json"
    if fz.exists():
        out |= main_blocks(json.loads(fz.read_text()))
    return out


def dump(m: dict) -> str:
    return json.dumps(m, indent=1, sort_keys=True) + "\n"


def main() -> None:
    EXP.mkdir(parents=True, exist_ok=True)
    idx_p = EXP / "manifest_index.json"
    idx = json.loads(idx_p.read_text()) if idx_p.exists() else {"order": [], "files": {}}
    for key, m in manifests().items():
        f = f"{key}.json"
        body = dump(m)
        if f in idx["files"]:
            if (EXP / f).read_text() != body:
                raise SystemExit(f"{f} is frozen and would change; refusing")
            continue
        (EXP / f).write_text(body)
        idx["files"][f] = {"runs": len(m["runs"]), "server": m["server"], "stage": m["stage"],
                           "sha256": hashlib.sha256(body.encode()).hexdigest()}
        idx["order"].append(key)
    idx_p.write_text(json.dumps(idx, indent=1, sort_keys=True) + "\n")
    print(json.dumps({k: v["runs"] for k, v in idx["files"].items()}))


if __name__ == "__main__":
    main()
