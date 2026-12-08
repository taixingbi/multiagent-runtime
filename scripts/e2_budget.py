"""E2-P0 planning model (CPU only): predicted wall time per workflow for each proposed cell and placement,
and the GPU budget. Uses the E1.6 cost model frozen in B00 (single RTX 3090, vLLM 0.17.1, S-orig):

    request e2e = 35 ms + 0.18 ms x uncached input + 20.1 ms x s(b) x output      (e1_6_deep_analysis.md)

with s(b) the per-step decode slowdown at decode batch b (E1.6 measured s(2)=1.000, s(4)=1.017, s(8)=1.053;
s(16) is NOT measured: 1.15 is an assumption, flagged as such and measured in V01).
Prefill is charged per GPU: a token is uncached on a GPU unless that GPU already computed it in this workflow
(or holds it warm). This is the placement-aware redundant-prefill model that H5 tests.

Predictions are planning numbers only: they set the budget and the pre-registered directions. The protocol's
decision rules use measured data.
"""

from __future__ import annotations

import json
import statistics as st
import sys
from dataclasses import dataclass, field

OVH, PRE, DEC = 0.035, 0.18e-3, 20.1e-3
S = {1: 1.0, 2: 1.0, 3: 1.008, 4: 1.017, 5: 1.026, 6: 1.035, 7: 1.044, 8: 1.053, 16: 1.15}
COMMON, INSTR, NOTE = 180, 220, 24  # system text, role template, private note (tokens, approximate)
RESET_S = 0.6  # per-workflow cache reset(s) + bookkeeping


def s(b: int) -> float:
    return S.get(b, S[16])


@dataclass
class GPU:
    have: set = field(default_factory=set)  # token-segment ids this GPU holds (cached)

    def uncached(self, segs: list[tuple[str, int]]) -> int:
        """Prefix semantics: cache hits stop at the first missing segment."""
        n, hit = 0, True
        for sid, ln in segs:
            if hit and sid in self.have:
                continue
            hit = False
            n += ln
        return n

    def add(self, segs):
        self.have.update(sid for sid, _ in segs)


def phase(gpus, reqs):
    """reqs: list of (gpu, segs, out). Requests of one phase start together; each GPU decodes its batch.
    Returns phase wall, per-GPU uncached tokens, per-GPU busy seconds."""
    per = {}
    for g, segs, out in reqs:
        per.setdefault(g, []).append((segs, out))
    wall, unc, busy = 0.0, {}, {}
    for g, items in per.items():
        b = len(items)
        u = []
        for sg, _ in items:  # same-batch requests share a cold prefix: computed once per GPU (E1.7-Prefix)
            u.append(gpus[g].uncached(sg))
            gpus[g].add(sg)
        pre = PRE * sum(u)  # chunked prefill of the batch, serialised on that GPU
        outs = sorted(o for _, o in items)
        dec, prev, alive = 0.0, 0, b  # decode: batch shrinks as short outputs finish
        for o in outs:
            dec += DEC * s(alive) * (o - prev)
            prev, alive = o, alive - 1
        t = OVH + pre + dec
        wall = max(wall, t)
        unc[g] = unc.get(g, 0) + sum(u)
        busy[g] = busy.get(g, 0.0) + t
        for (sg, o) in items:
            gpus[g].add(sg)
    return wall, unc, busy


def run(cell: dict, placement: str) -> dict:
    """Simulate one workflow. placement: B1G1 | B1G2 | B2 | B3. Returns wall, uncached per GPU, busy per GPU."""
    topo, k, n = cell["topo"], cell.get("k", 1), cell.get("n", 1)
    L, P, V = cell["L"], cell.get("P", 128), cell.get("V", 64)
    outs = cell["E"]  # list of per-branch (per-round) executor outputs
    uniq = cell.get("unique", 0)  # per-branch unique input (map-reduce prefill-heavy)
    gpus = {1: GPU(), 2: GPU()}
    for g in cell.get("warm", []):
        gpus[g].add([("sys", COMMON), ("ctx", L)])
    rr = [1]

    def place(role: str, i: int = 0, k_: int = 1) -> int:
        if placement == "B1G1":
            return 1
        if placement == "B1G2":
            return 2
        if placement == "B2":  # round-robin over issue order
            g = rr[0]
            rr[0] = 2 if g == 1 else 1
            return g
        # B3 topology-aware static: serial chain on GPU1; parallel stage split (LPT on declared budgets)
        if role != "executor" or k_ == 1:
            return 1
        return cell["_b3"][i]

    if placement == "B3" and k > 1:  # LPT with contiguous tie-break
        order = sorted(range(k), key=lambda i: (-outs[i], i)) if len(set(outs[:k])) > 1 else list(range(k))
        load, asg = {1: 0, 2: 0}, {}
        if len(set(outs[:k])) == 1:
            asg = {i: (1 if i < (k + 1) // 2 else 2) for i in range(k)}
        else:
            for i in order:
                g = 1 if load[1] <= load[2] else 2
                asg[i] = g
                load[g] += outs[i] + PRE / DEC * uniq
        cell["_b3"] = asg
    base = [("sys", COMMON), ("ctx", L), ("pinstr", INSTR)]
    wall, unc, busy = 0.0, {1: 0, 2: 0}, {1: 0.0, 2: 0.0}

    def acc(w, u, b):
        nonlocal wall
        wall += w
        for g in u:
            unc[g] += u[g]
            busy[g] += b[g]

    acc(*phase(gpus, [(place("planner"), base, P)]))
    hist = base + [("plan", P)]
    rounds = n if topo in ("T3", "T4") else 1
    for r in range(rounds):
        if topo in ("T1", "T3"):
            e = outs[r] if topo == "T3" else outs[0]
            segs = hist + [(f"einstr{r}", INSTR if r == 0 else 40)]
            acc(*phase(gpus, [(place("executor"), segs, e)]))
            hist = segs + [(f"e{r}", e)]
            vsegs = hist + [(f"vinstr{r}", INSTR if r == 0 else 40)]
            acc(*phase(gpus, [(place("verifier"), vsegs, V)]))
            hist = vsegs + [(f"v{r}", V)]
        else:
            reqs = []
            for i in range(k):
                segs = hist + [(f"einstr{r}", INSTR if r == 0 else 40), (f"note{r}_{i}", NOTE)]
                if uniq:
                    segs += [(f"u{i}", uniq)]
                reqs.append((place("executor", i, k), segs, outs[r * k + i] if topo == "T4" else outs[i]))
            acc(*phase(gpus, reqs))
            cands = sum(o for _, _, o in reqs)
            vsegs = (hist if not uniq else base + [("plan", P)]) + [(f"cands{r}", cands), (f"vinstr{r}", 60)]
            acc(*phase(gpus, [(place("verifier"), vsegs, V)]))
            hist = vsegs + [(f"v{r}", V)]
    return {"wall": wall, "unc": unc, "busy": busy}


def cells() -> list[dict]:
    Lt = [256]
    c = []
    add = lambda blk, name, pl, wf=12, **kw: c.append({"block": blk, "name": name, "placements": pl, "wf": wf, **kw})
    # M1 topology x placement, L = 1024 (medium)
    add("M1", "T1_light", ["B1G1", "B1G2", "B2"], topo="T1", L=1024, E=Lt)
    for k in (2, 4, 8):
        add("M1", f"T2k{k}_heavy", ["B1G1", "B2", "B3"] + (["B1G2"] if k == 4 else []), topo="T2", k=k, L=1024,
            E=[1024 // k] * k)
    add("M1", "T2k4_light", ["B1G1", "B2", "B3"], topo="T2", k=4, L=1024, E=[64] * 4)
    add("M1", "T3n4_light", ["B1G1", "B2"], topo="T3", n=4, L=1024, E=[128] * 4)
    add("M1", "T4k4n2_heavy", ["B1G1", "B2", "B3"], topo="T4", k=4, n=2, L=1024, E=[128] * 8)
    # M2 shared-prefix length
    for L in (256, 2048):
        add("M2", f"T2k4_heavy_L{L}", ["B1G1", "B2", "B3"], topo="T2", k=4, L=L, E=[256] * 4)
    add("M2", "T1_light_L2048", ["B1G1", "B2"], topo="T1", L=2048, E=Lt)
    # M3 imbalance and straggler
    add("M3", "T2k4_skewed", ["B1G1", "B2", "B3"], topo="T2", k=4, L=1024, E=[448, 320, 192, 64])
    add("M3", "T2k4_straggler", ["B1G1", "B2", "B3"], topo="T2", k=4, L=1024, E=[768, 96, 96, 96])
    # M4 prefill-heavy decomposition (map-reduce: unique long input per branch) and wide fan-out
    for k in (4, 8):
        add("M4", f"MRk{k}_prefill", ["B1G1", "B2", "B3"], topo="T2", k=k, L=256, E=[64] * k, unique=2800)
    add("M4", "T2k16_light", ["B1G1", "B3"], topo="T2", k=16, L=1024, E=[64] * 16)
    # M5 warm prefix: on both GPUs, or on GPU1 only (affinity)
    add("M5", "T2k4_heavy_L2048_warmboth", ["B1G1", "B2", "B3"], topo="T2", k=4, L=2048, E=[256] * 4, warm=[1, 2])
    add("M5", "T2k4_heavy_L2048_warmG1", ["B2", "B3"], topo="T2", k=4, L=2048, E=[256] * 4, warm=[1])
    add("M5", "T1_light_L2048_warmG1", ["B1G1", "B2"], topo="T1", L=2048, E=Lt, warm=[1])
    # M6 natural task decomposition (HotpotQA/GSM8K, partitioned evidence, quality); wall from E1.6 B05 (~10 s)
    add("M6", "T2k4p_natural", ["B1G1", "B2", "B3"], wf=24, topo="T2", k=4, L=1024, E=[200] * 4, natural=True)
    return c


def calibrate(path: str) -> dict:
    """Amendment 1 §12.3: replace s(b), decode step and prefill ms/token by V01 measurements (mean of both GPUs);
    s(b) for b between measured points is interpolated linearly."""
    global PRE, DEC
    from pathlib import Path
    v = json.loads(Path(path).read_text())
    meas = {}
    for b in (1, 2, 4, 8, 16):
        meas[b] = st.mean(v["decode"][g][str(b)]["s"] for g in ("1", "2"))
    DEC = st.mean(v["decode"][g]["1"]["step_ms_median"] for g in ("1", "2")) / 1000
    slopes = []
    for g in ("1", "2"):
        p = v["prefill"][g]
        slopes.append((p["2400"]["ttft_ms_median"] - p["400"]["ttft_ms_median"])
                      / (p["2400"]["prompt_tokens"] - p["400"]["prompt_tokens"]))
    PRE = st.mean(slopes) / 1000
    pts = sorted(meas)
    S.clear()
    for b in range(1, 17):
        lo = max(x for x in pts if x <= b)
        hi = min(x for x in pts if x >= b)
        S[b] = meas[lo] if lo == hi else meas[lo] + (meas[hi] - meas[lo]) * (b - lo) / (hi - lo)
    return {"s": {b: round(S[b], 4) for b in pts}, "dec_ms": round(DEC * 1000, 3), "pre_ms_per_token": round(PRE * 1000, 4)}


def main() -> None:
    cal = calibrate(sys.argv[sys.argv.index("--v01") + 1]) if "--v01" in sys.argv else None
    rows, tot = [], {}
    for cell in cells():
        res = {}
        for pl in cell["placements"]:
            r = run(dict(cell), pl)
            res[pl] = r
        ref = res.get("B1G1") or res[cell["placements"][0]]
        for pl, r in res.items():
            w = r["wall"]
            rows.append({"block": cell["block"], "cell": cell["name"], "placement": pl, "wf": cell["wf"],
                         "pred_wall_s": round(w, 2), "pred_ratio_vs_B1": round(w / ref["wall"], 3),
                         "uncached_g1": r["unc"][1], "uncached_g2": r["unc"][2],
                         "busy_gpu_s": round(r["busy"][1] + r["busy"][2], 2)})
            tot[cell["block"]] = tot.get(cell["block"], 0.0) + cell["wf"] * (w + RESET_S)
    json.dump({"calibration": cal or {"s": S, "dec_ms": DEC * 1000, "pre_ms_per_token": PRE * 1000, "source": "E1.6"},
               "rows": rows, "block_wall_s": {k: round(v) for k, v in tot.items()},
               "total_wall_s": round(sum(tot.values()))}, sys.stdout, indent=1)
    print()


if __name__ == "__main__":
    main()
