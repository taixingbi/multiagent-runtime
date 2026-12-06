"""G-T2 live: KV-usage gauge responsiveness vs KV events on B00 open-loop runs (protocol §7).

The gauge counts referenced blocks; KV events report hashed blocks stored/removed. Levels differ (freed blocks stay
cached), so we compare *onsets*: blocks newly stored per poll interval (events, event timestamps) vs the positive
gauge increment over the same interval. The lag is the event-series shift (-3..+3 s, 0.05 s steps) that maximises
the Pearson correlation. Poll interval is the runner's MetricsPoller (~1 s), so resolution is bounded by it.
Pass: |lag| <= 1 s on every run.  Output: results/e1_5s/tables/gt2_live.json
"""

import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "results/e1_5s/raw/pilot"


def lag_of(run: Path) -> dict:
    ts = [json.loads(x) for x in (run / "metrics_ts.jsonl").read_text().splitlines() if x.strip()]
    t = np.array([r["t"] for r in ts])
    g = np.array([r["vllm:kv_cache_usage_perc"] for r in ts])
    dg = np.clip(np.diff(g), 0, None)
    st = []
    for line in (run / "kv_events.jsonl").read_text().splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        n = sum(len(e[1]) for e in r["ev"] if e[0] == "S")
        if n:
            st.append((r["ts"], n))
    et = np.array([a for a, _ in st])
    en = np.array([b for _, b in st], dtype=float)
    best = (-2.0, 0.0)
    curve = {}
    for lag in np.arange(-3, 3.0001, 0.05):
        x = np.histogram(et + lag, bins=t, weights=en)[0]
        c = float(np.corrcoef(x, dg)[0, 1]) if x.std() > 0 and dg.std() > 0 else float("nan")
        curve[round(float(lag), 2)] = c
        if c == c and c > best[0]:
            best = (c, float(lag))
    return {"run": run.name, "poll_s": float(np.median(np.diff(t))), "lag_s": round(best[1], 2),
            "corr": round(best[0], 3), "corr_at_0": round(curve[0.0], 3), "n_polls": len(t)}


def main() -> None:
    rows = [lag_of(r) for r in sorted(RAW.glob("B00_rate_*"))]
    ok = all(abs(r["lag_s"]) <= 1.0 for r in rows)
    out = {"rule": "|lag| <= 1 s on every B00 open-loop run", "pass": ok, "runs": rows,
           "max_abs_lag_s": max(abs(r["lag_s"]) for r in rows)}
    (ROOT / "results/e1_5s/tables/gt2_live.json").write_text(json.dumps(out, indent=1))
    for r in rows:
        print(r)
    print("PASS" if ok else "FAIL", out["max_abs_lag_s"])


if __name__ == "__main__":
    main()
