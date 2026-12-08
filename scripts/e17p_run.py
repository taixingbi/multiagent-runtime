"""E1.7-Prefix pilot runner (docs/e1_7_prefix_protocol.md). Runs ON the GPU node against localhost, one session.

  python scripts/e17p_run.py --name V01 --stage val --reps 2 --ks 4 --ls 1024 [--mock]
  python scripts/e17p_run.py --name P01 --stage pilot --reps 10 --ks 2,4,8 --ls 256,1024,2048

One *execution* = one Planner -> k parallel Executors -> Verifier workflow under one strategy, on a cold prefix
cache (reset before every execution). Every (rep, k, L) cell builds one set of prompts; all strategies of that
cell use byte-identical executor prompts (checked by sha256 of the token ids), in a seeded random order.

Strategies (executor phase only; Planner and Verifier are identical):
  A  direct parallel: all k executors submitted at once (vLLM default APC)
  B  sequential warm-up: executor 0 first; the rest are submitted when its first token arrives (prefill done)
  C  shared-prefix precompute: tokenize the k prompts, take the exact common token prefix rounded down to a
     16-token block, prefill it with a 1-token /v1/completions request, then submit all k at once.
     Tokenize + warm-up time is inside the measured end-to-end time.
  D  warm upper bound (diagnostic): as C, but tokenize + warm-up are excluded from the timed segments.
  X  no-sharing counterfactual (diagnostic): as A, but each executor carries its own cache_salt, so no
     executor can reuse another's prefix blocks. Measures the redundancy that vLLM's same-batch reuse avoids.

Writes results/e1_7p/raw/<stage>/<name>/: executions.jsonl, request_ledger.jsonl, gpu.csv, metrics_ts.jsonl,
meta.json. Gold answers are never used (synthetic text only).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from e1.client import SAMPLING_PINS
from e1.tasks import synthetic_document
from e1.telemetry import GpuSampler, MetricsPoller, base_url_from_env, parse

ET = ZoneInfo("America/New_York")
MODEL = "Qwen/Qwen2.5-7B-Instruct"
BLOCK = 16
P_OUT, E_TOTAL, V_OUT, U_WORDS = 32, 256, 16, 40  # planner, executor total (split over k), verifier; suffix words
STRATS = ("A", "B", "C", "D", "X")
COUNTERS = ("vllm:prompt_tokens_total", "vllm:prompt_tokens_cached_total", "vllm:prefix_cache_hits_total",
            "vllm:prefix_cache_queries_total", "vllm:prompt_tokens_by_source_total[local_compute]",
            "vllm:prompt_tokens_by_source_total[local_cache_hit]", "vllm:iteration_tokens_total_sum",
            "vllm:iteration_tokens_total_count", "vllm:request_prefill_time_seconds_sum",
            "vllm:request_prefill_kv_computed_tokens_sum", "vllm:generation_tokens_total", "vllm:num_preemptions_total")


# ------------------------------------------------------------------ backend
class Backend:
    """Minimal streaming client with a first-token callback, /tokenize, a token-id warm-up and /metrics."""

    def __init__(self, url: str):
        self.url = url
        self.http = httpx.Client(base_url=url, timeout=300, limits=httpx.Limits(max_connections=32))

    def _ctl(self, method: str, path: str, **kw) -> httpx.Response:
        for attempt in range(3):
            try:
                with httpx.Client(base_url=self.url, timeout=60) as c:
                    r = c.request(method, path, **kw)
                r.raise_for_status()
                return r
            except httpx.TransportError:
                if attempt == 2:
                    raise
                time.sleep(1 + attempt)
        raise AssertionError

    def tokenize(self, messages: list[dict]) -> list[int]:
        return self._ctl("POST", "/tokenize", json={"model": MODEL, "messages": messages,
                                                   "add_generation_prompt": True}).json()["tokens"]

    def warm(self, token_ids: list[int]) -> dict:
        """Prefill `token_ids` (1 output token). Returns timing and the server's usage."""
        t0 = time.time()
        r = self.http.post("/v1/completions", json={"model": MODEL, "prompt": token_ids, "max_tokens": 1,
                                                   "temperature": 0.0})
        r.raise_for_status()
        u = r.json().get("usage") or {}
        return {"t_start": t0, "t_end": time.time(), "prompt_tokens": u.get("prompt_tokens"),
                "cached_tokens": (u.get("prompt_tokens_details") or {}).get("cached_tokens")}

    def chat(self, messages, max_tokens, on_first=None, cache_salt=None) -> dict:
        body = {"model": MODEL, "messages": messages, "max_tokens": max_tokens, "temperature": 0.0, "seed": 0,
                "stream": True, "stream_options": {"include_usage": True}, "ignore_eos": True,
                "min_tokens": max_tokens, **SAMPLING_PINS}
        if cache_salt:
            body["cache_salt"] = cache_salt
        t0, t1, text, usage, err = time.time(), None, [], {}, None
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
                                if on_first:
                                    on_first()
                            text.append(piece)
                    if ch.get("usage"):
                        usage = ch["usage"]
        except Exception as e:  # noqa: BLE001 - recorded, never retried silently
            err = repr(e)[:300]
        if t1 is None and on_first:
            on_first()  # never block a waiting strategy on a failed request
        return {"text": "".join(text), "t_start": t0, "t_first": t1, "t_end": time.time(),
                "prompt_tokens": usage.get("prompt_tokens"), "output_tokens": usage.get("completion_tokens"),
                "cached_tokens": (usage.get("prompt_tokens_details") or {}).get("cached_tokens"),
                "status": "error" if err else "ok", "error": err}

    def metrics(self) -> dict[str, float]:
        return parse(self._ctl("GET", "/metrics").text)

    def metrics_text(self) -> str:  # for MetricsPoller
        return self._ctl("GET", "/metrics").text

    def reset(self) -> int:
        return self._ctl("POST", "/reset_prefix_cache").status_code


class MockBackend:
    """Offline stand-in: word-level 'tokens', a per-block cache with same-batch reuse, synthetic timings."""

    def __init__(self, same_batch_reuse: bool = True):
        self.cache: set[str] = set()
        self.lock = threading.Lock()
        self.reuse = same_batch_reuse
        self.m = dict.fromkeys(COUNTERS, 0.0)

    def tokenize(self, messages):
        return [hash(w) % 50000 for m in messages for w in (m["role"] + " " + m["content"]).split()]

    def _hashes(self, toks, salt=None):
        out, h = [], salt or ""
        for i in range(len(toks) // BLOCK):
            h = hashlib.sha256((h + ",".join(map(str, toks[i * BLOCK:(i + 1) * BLOCK]))).encode()).hexdigest()
            out.append(h)
        return out

    def _prefill(self, toks, salt=None):
        hs = self._hashes(toks, salt)
        with self.lock:
            hit = 0
            for h in hs[: (len(toks) - 1) // BLOCK]:
                if h not in self.cache:
                    break
                hit += 1
            self.cache.update(hs)  # cached at allocation (vLLM V1 behaviour)
            cached = hit * BLOCK
            self.m["vllm:prompt_tokens_by_source_total[local_compute]"] += len(toks) - cached
            self.m["vllm:prompt_tokens_by_source_total[local_cache_hit]"] += cached
            self.m["vllm:prompt_tokens_total"] += len(toks)
        time.sleep(0.0001 * (len(toks) - cached))
        return cached

    def warm(self, token_ids):
        t0 = time.time()
        c = self._prefill(token_ids)
        return {"t_start": t0, "t_end": time.time(), "prompt_tokens": len(token_ids), "cached_tokens": c}

    def chat(self, messages, max_tokens, on_first=None, cache_salt=None):
        t0 = time.time()
        toks = self.tokenize(messages)
        c = self._prefill(toks, cache_salt)
        t1 = time.time()
        if on_first:
            on_first()
        time.sleep(0.0005 * max_tokens)
        return {"text": " ".join(f"w{i}" for i in range(max_tokens)), "t_start": t0, "t_first": t1,
                "t_end": time.time(), "prompt_tokens": len(toks), "output_tokens": max_tokens, "cached_tokens": c,
                "status": "ok", "error": None}

    def metrics(self):
        return dict(self.m)

    def metrics_text(self):
        return ""

    def reset(self):
        self.cache.clear()
        return 200


# ------------------------------------------------------------------ prompts
def doc_text(n_words: int, seed: int) -> str:
    return synthetic_document(n_words, seed, f"Shared document {seed}")


def planner_msgs(doc: str, k: int) -> list[dict]:
    return [{"role": "system", "content": "You are the Planner agent of a multi-agent pipeline."},
            {"role": "user", "content": f"DOCUMENTS:\n{doc}\n\nWrite a short plan that splits the work into {k} "
                                        "independent subtasks."}]


def executor_msgs(doc: str, plan: str, i: int, k: int, rep_seed: int) -> list[dict]:
    rnd = random.Random(rep_seed * 100 + i)
    words = " ".join(rnd.choice(["alpha", "beta", "gamma", "delta", "omega", "sigma", "kappa", "theta", "zeta",
                                 "lambda", "rho", "tau"]) + str(rnd.randint(0, 99)) for _ in range(U_WORDS))
    return [{"role": "system", "content": "You are an Executor agent of a multi-agent pipeline."},
            {"role": "user", "content": f"SHARED CONTEXT:\n{doc}\n\nPLAN:\n{plan}\n\n"
                                        f"YOUR SUBTASK ({i + 1} of {k}): {words}"}]


def verifier_msgs(outs: list[str]) -> list[dict]:
    body = "\n\n".join(f"[Result {i + 1}]\n{o}" for i, o in enumerate(outs))
    return [{"role": "system", "content": "You are the Verifier agent of a multi-agent pipeline."},
            {"role": "user", "content": f"Check these executor results and reply with a verdict.\n\n{body}"}]


def lcp(seqs: list[list[int]]) -> int:
    n = min(map(len, seqs))
    for j in range(n):
        t = seqs[0][j]
        if any(s[j] != t for s in seqs[1:]):
            return j
    return n


def calibrate_doc(be, target: int, k: int, seed: int) -> tuple[str, int]:
    """Choose the document word count so the executors' common token prefix (with a placeholder plan of
    P_OUT words) is closest to `target` tokens. Untimed, uses /tokenize only."""
    plan = " ".join(["step"] * P_OUT)

    def L(nw):
        d = doc_text(nw, seed)
        return lcp([be.tokenize(executor_msgs(d, plan, i, k, seed)) for i in range(2)])

    lo, hi = 10, 4 * target
    while lo < hi:
        mid = (lo + hi) // 2
        if L(mid) < target:
            lo = mid + 1
        else:
            hi = mid
    best = min((lo - 1, lo), key=lambda nw: abs(L(nw) - target)) if lo > 10 else lo
    return doc_text(best, seed), best


# ------------------------------------------------------------------ one execution
def execute(be, strat: str, doc: str, k: int, rep_seed: int, exec_id: str, led: list) -> dict:
    """One workflow under one strategy, cold cache. Returns the execution record."""
    rec = {"exec_id": exec_id, "strategy": strat, "k": k}
    seg = []  # timed segments (start, end); D excludes its warm-up

    def req(node, role, msgs, n_out, **kw):
        g = be.chat(msgs, n_out, **kw)
        led.append({"exec_id": exec_id, "strategy": strat, "node": node, "role": role, **{x: g[x] for x in g
                    if x != "text"}, "ttft_ms": None if g["t_first"] is None else 1000 * (g["t_first"] - g["t_start"])})
        return g

    t0 = time.time()
    p = req("planner", "planner", planner_msgs(doc, k), P_OUT)
    msgs = [executor_msgs(doc, p["text"], i, k, rep_seed) for i in range(k)]
    out_i = E_TOTAL // k
    t_exec0 = time.time()
    seg.append((t0, t_exec0))
    warm = None
    tok_s = 0.0
    if strat in ("C", "D"):
        tt = time.time()
        with ThreadPoolExecutor(k) as ex:
            toks = list(ex.map(be.tokenize, msgs))
        tok_s = time.time() - tt
        L = lcp(toks)
        La = (L // BLOCK) * BLOCK
        warm = be.warm(toks[0][:La]) if La >= BLOCK else None
        rec |= {"lcp_tokens": L, "lcp_aligned": La, "tokenize_s": tok_s, "warm": warm}
        if strat == "D":  # diagnostic upper bound: warm-up is not timed
            t_exec0 = time.time()
    res: list = [None] * k
    if strat == "B":
        ev = threading.Event()
        with ThreadPoolExecutor(k) as ex:
            f0 = ex.submit(req, "executor_0", "executor", msgs[0], out_i, on_first=ev.set)
            ev.wait()
            t_gate = time.time()
            fs = [ex.submit(req, f"executor_{i}", "executor", msgs[i], out_i) for i in range(1, k)]
            res = [f0.result()] + [f.result() for f in fs]
        rec["gate_wait_s"] = t_gate - t_exec0
    else:
        salt = (lambda i: f"{exec_id}-{i}") if strat == "X" else (lambda i: None)
        with ThreadPoolExecutor(k) as ex:
            fs = [ex.submit(req, f"executor_{i}", "executor", msgs[i], out_i, cache_salt=salt(i)) for i in range(k)]
            res = [f.result() for f in fs]
    t_exec1 = time.time()
    seg.append((t_exec0, t_exec1))
    v = req("verifier", "verifier", verifier_msgs([r["text"] for r in res]), V_OUT)
    t1 = time.time()
    seg.append((t_exec1, t1))
    ex_start = min(r["t_start"] for r in res)
    rec |= {"t0": t0, "t1": t1, "e2e_s": sum(b - a for a, b in seg), "wall_s": t1 - t0,
            "planner_s": p["t_end"] - p["t_start"], "exec_phase_s": t_exec1 - t_exec0,
            "exec_prefill_phase_s": max(r["t_first"] or r["t_end"] for r in res) - t_exec0,
            "exec_requests_s": t_exec1 - ex_start, "verifier_s": v["t_end"] - v["t_start"],
            "orchestration_s": (t_exec0 - p["t_end"]) + (v["t_start"] - t_exec1),
            "exec_prompt_tokens": [r["prompt_tokens"] for r in res], "exec_cached_tokens": [r["cached_tokens"] for r in res],
            "exec_ttft_ms": [None if r["t_first"] is None else 1000 * (r["t_first"] - r["t_start"]) for r in res],
            "exec_output_tokens": sum(r["output_tokens"] or 0 for r in res),
            "planner_prompt_tokens": p["prompt_tokens"], "planner_cached_tokens": p["cached_tokens"],
            "verifier_prompt_tokens": v["prompt_tokens"], "verifier_cached_tokens": v["cached_tokens"],
            "plan_sha": hashlib.sha256(p["text"].encode()).hexdigest()[:16],
            "exec_msgs_sha": hashlib.sha256(json.dumps(msgs).encode()).hexdigest()[:16],
            "status": "ok" if all(x["status"] == "ok" for x in (p, v, *res)) else "error"}
    return rec


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--stage", required=True, choices=["val", "pilot", "dev"])
    ap.add_argument("--reps", type=int, required=True)
    ap.add_argument("--ks", default="2,4,8")
    ap.add_argument("--ls", default="256,1024,2048")
    ap.add_argument("--strategies", default=",".join(STRATS))
    ap.add_argument("--seed", type=int, default=1701)
    ap.add_argument("--gap", type=float, default=0.3)
    ap.add_argument("--mock", action="store_true")
    a = ap.parse_args()
    out = ROOT / "results/e1_7p" / ("_mock" if a.mock else f"raw/{a.stage}") / a.name
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} exists and is not empty")
    out.mkdir(parents=True, exist_ok=True)
    url = None if a.mock else base_url_from_env()
    be = MockBackend() if a.mock else Backend(url)
    ks, ls = [int(x) for x in a.ks.split(",")], [int(x) for x in a.ls.split(",")]
    strats = a.strategies.split(",")
    rnd = random.Random(a.seed)
    sampler = poller = None
    if not a.mock:
        sampler = GpuSampler(out / "gpu.csv", period_ms=100)
        poller = MetricsPoller(Backend(url), out / "metrics_ts.jsonl", period_s=0.25)
        sampler.start()
        poller.start()
    meta = {"name": a.name, "stage": a.stage, "args": vars(a), "model": MODEL, "block": BLOCK,
            "outputs": {"planner": P_OUT, "executor_total": E_TOTAL, "verifier": V_OUT, "suffix_words": U_WORDS},
            "git": os.environ.get("E1_GIT", ""), "start_et": datetime.now(ET).isoformat(timespec="seconds"),
            "client_host": "gpu-node-1 (localhost)" if os.environ.get("E1_NODE_LOCAL") == "1" else "local"}
    T0 = time.time()
    n_bad = 0
    with (out / "executions.jsonl").open("w") as fe, (out / "request_ledger.jsonl").open("w") as fl:
        for rep in range(a.reps):
            cells = [(k, L) for k in ks for L in ls]
            rnd.shuffle(cells)
            for k, L in cells:
                rep_seed = a.seed * 1000 + rep * 100 + k * 10 + ls.index(L)
                doc, nw = calibrate_doc(be, L, k, rep_seed)
                order = strats[:]
                rnd.shuffle(order)
                for pos, s in enumerate(order):
                    be.reset()
                    time.sleep(a.gap)
                    m0 = be.metrics()
                    led: list = []
                    eid = f"{a.name}-r{rep}-k{k}-L{L}-{s}"
                    rec = execute(be, s, doc, k, rep_seed, eid, led)
                    m1 = be.metrics()
                    rec |= {"rep": rep, "L_target": L, "doc_words": nw, "order_pos": pos, "order": "".join(order),
                            "server": {c: (m1.get(c, 0) - m0.get(c, 0)) if c in m1 else None for c in COUNTERS}}
                    n_bad += rec["status"] != "ok"
                    fe.write(json.dumps(rec, default=str) + "\n")
                    fe.flush()
                    for x in led:
                        fl.write(json.dumps(x, default=str) + "\n")
                    fl.flush()
            print(json.dumps({"rep": rep, "elapsed_s": round(time.time() - T0, 1)}), flush=True)
    for s in (poller, sampler):
        if s:
            s.stop()
    meta |= {"end_et": datetime.now(ET).isoformat(timespec="seconds"), "wall_s": round(time.time() - T0, 1),
             "failed_executions": n_bad,
             "cache_config_info": "" if a.mock else next((x for x in be.metrics_text().splitlines()
                                                          if x.startswith("vllm:cache_config_info{")), "")}
    (out / "meta.json").write_text(json.dumps(meta, indent=1, sort_keys=True))
    print(json.dumps({"name": a.name, "wall_s": meta["wall_s"], "failed": n_bad}))
    if n_bad:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
