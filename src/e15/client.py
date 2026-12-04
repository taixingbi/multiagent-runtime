"""Streaming client with per-chunk timestamps (inter-token latency), a black-box guard, and a mock.

The request body is exactly E1's (same sampling pins, fixed-output switches, streaming usage), so E1.5 requests are
comparable to E1. The only addition is recording the arrival time of every content chunk.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field

from e1.client import SAMPLING_PINS, Gen, MockClient, VLLMClient, mock_tokenize


@dataclass
class SGen(Gen):
    chunk_ts: list[float] = field(default_factory=list)

    def itl(self) -> dict:
        """Inter-chunk gaps in ms (with streaming, one chunk is usually one token)."""
        g = [(b - a) * 1000 for a, b in zip(self.chunk_ts, self.chunk_ts[1:], strict=False)]
        if not g:
            return {"n_chunks": len(self.chunk_ts), "itl_mean_ms": None, "itl_p50_ms": None, "itl_p99_ms": None,
                    "itl_max_ms": None}
        s = sorted(g)
        q = lambda p: s[min(len(s) - 1, round(p * (len(s) - 1)))]
        return {"n_chunks": len(self.chunk_ts), "itl_mean_ms": sum(g) / len(g), "itl_p50_ms": q(0.5),
                "itl_p99_ms": q(0.99), "itl_max_ms": s[-1]}


class StreamClient(VLLMClient):
    def chat(self, messages, max_tokens, temperature=0.0, seed=0, fixed_output=False, response_format=None) -> SGen:
        body = {"model": self.model, "messages": messages, "max_tokens": max_tokens, "temperature": temperature,
                "seed": seed, "stream": True, "stream_options": {"include_usage": True}, **SAMPLING_PINS}
        if fixed_output:
            body |= {"ignore_eos": True, "min_tokens": max_tokens}
        if response_format is not None:
            body["response_format"] = response_format
        t0, text, usage, fin, ts = time.time(), [], {}, None, []
        try:
            with self.http.stream("POST", "/v1/chat/completions", json=body) as r:
                r.raise_for_status()
                for line in r.iter_lines():
                    if not line.startswith("data: ") or line == "data: [DONE]":
                        continue
                    ch = json.loads(line[6:])
                    for c in ch.get("choices") or []:
                        piece = (c.get("delta") or {}).get("content")
                        if piece:
                            ts.append(time.time())
                            text.append(piece)
                        fin = c.get("finish_reason") or fin
                    if ch.get("usage"):
                        usage = ch["usage"]
        except Exception as e:  # noqa: BLE001 - recorded as a failed request, never retried silently
            return SGen("".join(text), None, None, None, t0, ts[0] if ts else None, time.time(), "error", fin,
                        repr(e)[:300], ts)
        det = usage.get("prompt_tokens_details") or {}
        return SGen("".join(text), usage.get("prompt_tokens"), usage.get("completion_tokens"),
                    det.get("cached_tokens"), t0, ts[0] if ts else None, time.time(), "ok", fin, None, ts)


class TelemetryForbidden(RuntimeError):
    pass


class GuardedClient:
    """Wraps the request client for black-box conditions: generation only. Any server-telemetry or control call
    raises, so a black-box scheduler cannot read /metrics even by accident (protocol section 9)."""

    def __init__(self, inner):
        self._inner = inner

    def chat(self, *a, **k):
        return self._inner.chat(*a, **k)

    def metrics_text(self):
        raise TelemetryForbidden("server telemetry is not available in black-box mode")

    def tokenize(self, *a, **k):
        raise TelemetryForbidden("server tokenizer is not available in black-box mode")

    def reset_prefix_cache(self):
        raise TelemetryForbidden("cache control is not available in black-box mode")

    def close(self):
        self._inner.close()


class MockStreamClient(MockClient):
    """E1's mock (block-cache APC model) plus chunk timestamps and an optional load model: each request's latency
    grows with the number of requests in flight, and KV usage = tokens in flight / capacity. Functional tests only;
    never a performance claim."""

    def __init__(self, *a, sleep_scale: float = 0.0, **k):
        super().__init__(*a, **k)
        self.sleep_scale, self.inflight, self.inflight_tokens = sleep_scale, 0, 0

    def chat(self, messages, max_tokens, temperature=0.0, seed=0, fixed_output=False, response_format=None) -> SGen:
        n_in = len(mock_tokenize(messages))
        with self.lock:
            self.inflight += 1
            self.inflight_tokens += n_in + max_tokens
            load = self.inflight
        try:
            g = super().chat(messages, max_tokens, temperature, seed, fixed_output, response_format)
            if self.sleep_scale:
                time.sleep((g.t_end - g.t_start) * self.sleep_scale * (1 + 0.1 * load))
            n = g.completion_tokens or 1
            span = (g.t_end - g.t_first) if g.t_first else 0.0
            ts = [g.t_first + span * i / max(1, n - 1) for i in range(n)] if g.t_first else []
            return SGen(g.text, g.prompt_tokens, g.completion_tokens, g.cached_tokens, g.t_start, g.t_first, g.t_end,
                        g.status, g.finish_reason, g.error, ts)
        finally:
            with self.lock:
                self.inflight -= 1
                self.inflight_tokens -= n_in + max_tokens

    def metrics_text(self) -> str:
        cap_tok = self.cache.cap * 16
        return (super().metrics_text()
                + f'vllm:kv_cache_usage_perc{{engine="0"}} {min(1.0, self.inflight_tokens / cap_tok)}\n'
                + f'vllm:num_requests_running{{engine="0"}} {self.inflight}\n'
                + 'vllm:num_requests_waiting{engine="0"} 0\nvllm:num_preemptions_total{engine="0"} 0\n')
