"""Server telemetry: Prometheus /metrics snapshots (vLLM 0.17.1 names, see docs/e1_metrics_registry.md) and an
nvidia-smi sampler on the GPU node (via ssh). Only metrics that exist on the server are read; missing ones are
reported as None, never synthesised."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

COUNTERS = (
    "vllm:prefix_cache_queries_total",
    "vllm:prefix_cache_hits_total",
    "vllm:prompt_tokens_total",
    "vllm:prompt_tokens_cached_total",
    "vllm:prompt_tokens_recomputed_total",
    "vllm:generation_tokens_total",
    "vllm:num_preemptions_total",
    "vllm:request_success_total",
)
GAUGES = ("vllm:kv_cache_usage_perc", "vllm:num_requests_running", "vllm:num_requests_waiting")
HISTS = (
    "vllm:time_to_first_token_seconds",
    "vllm:request_prefill_time_seconds",
    "vllm:request_decode_time_seconds",
    "vllm:request_queue_time_seconds",
    "vllm:e2e_request_latency_seconds",
    "vllm:request_prefill_kv_computed_tokens",
    "vllm:kv_block_lifetime_seconds",
    "vllm:kv_block_idle_before_evict_seconds",
    "vllm:kv_block_reuse_gap_seconds",
)
_LINE = re.compile(r"^([a-zA-Z_:][\w:]*)(\{[^}]*\})?\s+([-\d.eE+naNinf]+)$")


def parse(text: str) -> dict[str, float]:
    """Sum each metric family over label sets (single engine, single model)."""
    out: dict[str, float] = {}
    for line in text.splitlines():
        if not line or line[0] == "#":
            continue
        m = _LINE.match(line)
        if not m:
            continue
        name, labels, val = m.group(1), m.group(2) or "", float(m.group(3))
        if name.endswith(("_bucket", "_created")):
            continue
        if name == "vllm:prompt_tokens_by_source_total":
            src = re.search(r'source="([^"]+)"', labels)
            name = f"{name}[{src.group(1) if src else '?'}]"
        out[name] = out.get(name, 0.0) + val
    return out


def snapshot(client) -> dict[str, float]:
    t = client.metrics_text()
    return parse(t) if t else {}


def delta(a: dict[str, float], b: dict[str, float]) -> dict[str, float | None]:
    keys = set(COUNTERS) | {f"{h}_sum" for h in HISTS} | {f"{h}_count" for h in HISTS}
    keys |= {k for k in b if k.startswith("vllm:prompt_tokens_by_source_total[")}
    return {k: (b[k] - a.get(k, 0.0)) if k in b else None for k in sorted(keys)}


class GpuSampler:
    """`nvidia-smi --query-gpu ... -lms` on the node, streamed to a local CSV. Read-only on the node."""

    def __init__(self, out: Path, host: str = "gpu-node-1", period_ms: int = 500):
        self.out, self.host, self.period = out, host, period_ms
        self.p: subprocess.Popen | None = None

    def start(self) -> None:
        q = "timestamp,utilization.gpu,memory.used,power.draw,temperature.gpu,clocks.sm"
        self.f = self.out.open("w")
        self.f.write(q + "\n")
        self.f.flush()
        if os.environ.get("E1_NODE_LOCAL") == "1":  # running on the GPU node itself (E-D11): no ssh hop
            self.p = subprocess.Popen(
                ["nvidia-smi", f"--query-gpu={q}", "--format=csv,noheader,nounits", "-lms", str(self.period)],
                stdout=self.f, stderr=subprocess.DEVNULL)
            return
        self.p = subprocess.Popen(
            ["ssh", "-o", "BatchMode=yes", self.host,
             (f"echo $$ > /tmp/e1_gpu_sampler.pid; exec nvidia-smi --query-gpu={q} --format=csv,noheader,nounits "
              f"-lms {self.period}")],
            stdout=self.f, stderr=subprocess.DEVNULL)

    def stop(self) -> None:
        if self.p:
            self.p.terminate()
            self.p.wait(timeout=10)
            if os.environ.get("E1_NODE_LOCAL") != "1":
                subprocess.run(["ssh", "-o", "BatchMode=yes", self.host,
                                "kill $(cat /tmp/e1_gpu_sampler.pid) 2>/dev/null; rm -f /tmp/e1_gpu_sampler.pid"],
                               check=False, capture_output=True)
        self.f.close()


def _dotenv(key: str) -> str | None:
    """Value from the repository's git-ignored .env, if present."""
    p = Path(__file__).resolve().parents[2] / ".env"
    if not p.exists():
        return None
    for line in p.read_text().splitlines():
        k, sep, v = line.strip().partition("=")
        if sep and k == key:
            return v.strip().strip("'\"")
    return None


def base_url_from_env() -> str:
    """E1_BASE_URL (environment, then .env), else the MultiAgentFailBench node-1 variable, /v1 removed. Never logged."""
    u = os.environ.get("E1_BASE_URL") or _dotenv("E1_BASE_URL") or os.environ.get("AFB_QWEN_BASE_URL", "")
    return re.sub(r"/v1/?$", "", u)


class MetricsPoller:
    """Polls the server's /metrics every `period_s` and appends gauge and counter values to a JSONL file:
    kv_cache_usage_perc, num_requests_running/waiting, preemptions and prefix-cache counters. Used for
    utilization-over-time and queueing (B07). The client is used only for GET /metrics."""

    FIELDS = (*GAUGES, "vllm:num_preemptions_total", "vllm:prefix_cache_queries_total",
              "vllm:prefix_cache_hits_total")

    def __init__(self, client, out: Path, period_s: float = 1.0):
        import threading

        self.client, self.out, self.period = client, out, period_s
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._loop, daemon=True)

    def _loop(self) -> None:
        import json
        import time

        with self.out.open("a") as f:
            while not self._stop.is_set():
                t = time.time()
                try:
                    m = parse(self.client.metrics_text())
                    row = {"t": t, **{k: m.get(k) for k in self.FIELDS}}
                except Exception as e:  # noqa: BLE001 - a missed sample is recorded, never fatal
                    row = {"t": t, "error": repr(e)[:200]}
                f.write(json.dumps(row) + "\n")
                f.flush()
                self._stop.wait(self.period)

    def start(self) -> None:
        self._t.start()

    def stop(self) -> None:
        self._stop.set()
        self._t.join(timeout=5)
