"""Streaming OpenAI-compatible client for one vLLM endpoint, plus an offline mock backend.

Per request it records wall-clock start, time of the first streamed chunk carrying text (TTFT), end,
prompt/completion tokens and `prompt_tokens_details.cached_tokens` (server-reported; needs the server flag
--enable-prompt-tokens-details). Token ids of the rendered prompt come from vLLM's /tokenize endpoint with
the same chat template (used for token-level longest-common-prefix analysis).

The endpoint URL is read from the environment (E1_BASE_URL) and never written to traces.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from dataclasses import dataclass

import httpx

from e1.cache_sim import BlockCache, block_hashes


@dataclass
class Gen:
    text: str
    prompt_tokens: int | None
    completion_tokens: int | None
    cached_tokens: int | None
    t_start: float  # epoch seconds
    t_first: float | None
    t_end: float
    status: str
    finish_reason: str | None = None
    error: str | None = None

    @property
    def ttft_ms(self) -> float | None:
        return None if self.t_first is None else (self.t_first - self.t_start) * 1000

    @property
    def e2e_ms(self) -> float:
        return (self.t_end - self.t_start) * 1000


# Explicit sampling pins (E-D07): the server runs with generation_config=auto, which would otherwise apply the
# model's generation_config.json defaults silently. Values match MultiAgentFailBench's Qwen-7B pins; with
# temperature 0 only repetition_penalty affects outputs.
SAMPLING_PINS = {"top_p": 0.8, "top_k": 20, "repetition_penalty": 1.05}


class VLLMClient:
    def __init__(self, base_url: str | None = None, model: str = "Qwen/Qwen2.5-7B-Instruct", timeout: float = 300):
        self.base_url = base_url or os.environ["E1_BASE_URL"]
        self.model = model
        self.http = httpx.Client(base_url=self.base_url, timeout=timeout)

    def _ctl(self, method: str, path: str, **kw) -> httpx.Response:
        """Control/telemetry call (never a measured request): up to 3 attempts on transport errors, each on a
        fresh connection, because a stale keep-alive connection can be dropped by the server (E-D10)."""
        for attempt in range(3):
            try:
                with httpx.Client(base_url=self.base_url, timeout=60) as c:
                    r = c.request(method, path, **kw)
                r.raise_for_status()
                return r
            except httpx.TransportError:
                if attempt == 2:
                    raise
                time.sleep(1 + attempt)
        raise AssertionError("unreachable")

    def tokenize(self, messages: list[dict]) -> list[int]:
        r = self._ctl("POST", "/tokenize", json={"model": self.model, "messages": messages, "add_generation_prompt": True})
        return r.json()["tokens"]

    def chat(self, messages: list[dict], max_tokens: int, temperature: float = 0.0, seed: int = 0,
             fixed_output: bool = False, response_format: dict | None = None) -> Gen:
        body = {"model": self.model, "messages": messages, "max_tokens": max_tokens, "temperature": temperature,
                "seed": seed, "stream": True, "stream_options": {"include_usage": True}, **SAMPLING_PINS}
        if fixed_output:  # controlled output length for microbenchmarks (vLLM extra sampling params)
            body |= {"ignore_eos": True, "min_tokens": max_tokens}
        if response_format is not None:
            body["response_format"] = response_format
        t0, t1, text, usage, fin = time.time(), None, [], {}, None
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
                            if t1 is None:
                                t1 = time.time()
                            text.append(piece)
                        fin = c.get("finish_reason") or fin
                    if ch.get("usage"):
                        usage = ch["usage"]
        except Exception as e:  # noqa: BLE001 - recorded as a failed request, never retried silently
            return Gen("".join(text), None, None, None, t0, t1, time.time(), "error", fin, repr(e)[:300])
        det = usage.get("prompt_tokens_details") or {}
        return Gen("".join(text), usage.get("prompt_tokens"), usage.get("completion_tokens"),
                   det.get("cached_tokens"), t0, t1, time.time(), "ok", fin)

    def metrics_text(self) -> str:
        return self._ctl("GET", "/metrics").text

    def reset_prefix_cache(self) -> int:
        return self._ctl("POST", "/reset_prefix_cache").status_code

    def close(self) -> None:
        self.http.close()


def mock_tokenize(messages: list[dict]) -> list[int]:
    """Deterministic stand-in tokenizer: chat-template markers + one id per whitespace word."""
    ids = []
    for m in messages:
        ids += [1, hash_word(m["role"])]
        ids += [hash_word(w) for w in m["content"].split()]
        ids.append(2)
    return ids + [1, hash_word("assistant")]


def hash_word(w: str) -> int:
    return int(hashlib.md5(w.encode()).hexdigest()[:6], 16) + 10


class MockClient:
    """Offline backend for tests and dry runs: APC modelled with BlockCache, latency = a + b*uncached + c*out."""

    def __init__(self, capacity_blocks: int = 4662, enable_cache: bool = True, a_ms: float = 15, b_ms: float = 0.08,
                 c_ms: float = 20, speed: float = 0.0):
        self.cache = BlockCache(capacity_blocks)
        self.enable, self.a, self.b, self.c, self.speed = enable_cache, a_ms, b_ms, c_ms, speed
        self.lock = threading.Lock()
        self.model = "mock"

    def tokenize(self, messages):
        return mock_tokenize(messages)

    def chat(self, messages, max_tokens, temperature=0.0, seed=0, fixed_output=False, response_format=None) -> Gen:
        toks = mock_tokenize(messages)
        hs = block_hashes(toks)
        with self.lock:
            n = self.cache.lookup(hs) if self.enable else 0
            if n * 16 >= len(toks) and n:
                n -= 1
            if self.enable:
                self.cache.acquire(hs, 0, time.time())
                self.cache.release(hs)
        cached = n * 16
        out = _mock_answer(messages)
        n_out = max_tokens if fixed_output else min(max_tokens, len(out.split()))
        t0 = time.time()
        ttft = (self.a + self.b * (len(toks) - cached)) / 1000
        if self.speed:
            time.sleep(ttft * self.speed)
        t1 = t0 + ttft
        t2 = t1 + self.c * n_out / 1000
        return Gen(out, len(toks), n_out, cached if self.enable else 0, t0, t1, t2, "ok", "stop")

    def metrics_text(self) -> str:
        return f'vllm:cache_config_info{{block_size="16",enable_prefix_caching="{self.enable}"}} 1.0\n'

    def reset_prefix_cache(self) -> int:
        with self.lock:
            self.cache = BlockCache(self.cache.cap)
        return 200

    def close(self) -> None:
        pass


def _mock_answer(messages: list[dict]) -> str:
    """MAFB-contract JSON for the role whose template appears last in the request."""
    text = "\n".join(m["content"] for m in messages)
    pos = {r: text.rfind(f"You are the {r} in a multi-agent pipeline") for r in ("Planner", "Executor", "Verifier")}
    role = max(pos, key=pos.get) if max(pos.values()) >= 0 else "Planner"
    if role == "Verifier":
        return json.dumps({"rationale": "The candidate follows the plan.", "decision": "accept", "answer": None})
    if role == "Executor":
        return json.dumps({"reasoning": "Step 1 done. Step 2 done.", "intermediate": ["40 + 2"], "answer": "42"})
    return json.dumps({"facts": ["the task"], "assumptions": [], "subtasks": ["Read the task.", "Compute.", "Report."]})
