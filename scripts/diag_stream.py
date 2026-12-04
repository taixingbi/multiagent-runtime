"""Diagnostic (E-D11): do E1's telemetry samplers perturb streaming latency?

  uv run python scripts/diag_stream.py --cond none|smi|poll|both [--n 12]

Sends n sequential requests (synthetic ~1,800-token prompt, unique per request so nothing is cached beyond the
template, 64 fixed output tokens) and records the arrival time of every streamed chunk: TTFT, decode time and the
largest inter-chunk gap. Writes results/e1/diag/stream_<cond>.jsonl.
"""

from __future__ import annotations

import argparse
import itertools
import json
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from e1.client import SAMPLING_PINS, VLLMClient
from e1.tasks import synthetic_document
from e1.telemetry import GpuSampler, MetricsPoller, base_url_from_env


def one(http: httpx.Client, model: str, seed: int) -> dict:
    msgs = [{"role": "system", "content": "Summarise the document."},
            {"role": "user", "content": synthetic_document(1300, 70_000 + seed)}]
    body = {"model": model, "messages": msgs, "max_tokens": 64, "temperature": 0.0, "seed": 0, "stream": True,
            "ignore_eos": True, "min_tokens": 64, **SAMPLING_PINS}
    t0 = time.time()
    times = []
    with http.stream("POST", "/v1/chat/completions", json=body) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            if line.startswith("data: ") and line != "data: [DONE]":
                ch = json.loads(line[6:])
                if any((c.get("delta") or {}).get("content") for c in ch.get("choices") or []):
                    times.append(time.time())
    gaps = [b - a for a, b in itertools.pairwise(times)]
    return {"seed": seed, "ttft_ms": (times[0] - t0) * 1000, "decode_ms": (times[-1] - times[0]) * 1000,
            "max_gap_ms": max(gaps) * 1000 if gaps else None, "chunks": len(times)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cond", required=True, choices=["none", "smi", "poll", "both"])
    ap.add_argument("--n", type=int, default=12)
    a = ap.parse_args()
    out = ROOT / "results/e1/diag"
    out.mkdir(parents=True, exist_ok=True)
    url = base_url_from_env()
    smi = GpuSampler(out / f"gpu_{a.cond}.csv") if a.cond in ("smi", "both") else None
    poll = MetricsPoller(VLLMClient(url), out / f"metrics_{a.cond}.jsonl") if a.cond in ("poll", "both") else None
    for s in (smi, poll):
        if s:
            s.start()
    time.sleep(2)
    rows = []
    with httpx.Client(base_url=url, timeout=120) as http:
        for i in range(a.n):
            rows.append({"cond": a.cond, **one(http, "Qwen/Qwen2.5-7B-Instruct", {"none": 1, "smi": 2, "poll": 3, "both": 4}[a.cond] * 100 + i)})
    for s in (poll, smi):
        if s:
            s.stop()
    (out / f"stream_{a.cond}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    med = sorted(r["ttft_ms"] for r in rows)[len(rows) // 2]
    print(json.dumps({"cond": a.cond, "ttft_med": round(med), "ttft_max": round(max(r["ttft_ms"] for r in rows)),
                      "max_gap_max": round(max(r["max_gap_ms"] for r in rows)),
                      "decode_med": round(sorted(r["decode_ms"] for r in rows)[len(rows) // 2])}))


if __name__ == "__main__":
    main()
