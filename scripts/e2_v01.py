"""E2 V01 validation (protocol §7). Runs ON gpu-node-1 against both replicas over 10.10.10.x. Not confirmatory.

  python scripts/e2_v01.py --name V01

Sections (results/e2/raw/val/<name>/v01.json + gpu1.csv + per-section request logs):
  idle      20 s with nothing running (idle board power; GPU 2's sampler runs from the block driver)
  parity    cache_config_info, /v1/models, /version, tokenize probes on both GPUs
  reset     repeat -> cached > 0; reset -> cached == 0 (both GPUs)
  account   per-request cached_tokens sum vs prompt_tokens_by_source[local_cache_hit] delta (both GPUs)
  prefill   TTFT of uncached prompts of ~512 / 2,048 / 3,072 tokens, max_tokens 1, 5 reps (cache reset each)
  decode    per-step decode time at batch b in {1, 2, 4, 8, 16}, 256 fixed output tokens, 3 reps -> s(b)
  network   /health and /tokenize latency, local vs remote (60 each)
  plumbing  one workflow per topology x placement (T1, T2k4, T3n4, T4, MR k4) -> ledger gpu == rule
  determinism  T2k4_heavy task under B1G1 twice and B1G2 twice: identical outputs / uncached counts
"""

from __future__ import annotations

import argparse
import json
import statistics as st
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import httpx
from e2_run import tasks_for

from e1.client import VLLMClient
from e1.tasks import synthetic_document, synthetic_task
from e1.telemetry import GpuSampler, parse
from e2.cells import BY_NAME
from e2.placement import assign
from e2.runtime import Workflow

URL = {1: "http://10.10.10.1:8000", 2: "http://10.10.10.2:8000"}
LH = "vllm:prompt_tokens_by_source_total[local_cache_hit]"


def msgs_for(words: int, seed: int) -> list[dict]:
    return [{"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": synthetic_document(words, seed, f"Doc {seed}") + "\n\nSummarize."}]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    a = ap.parse_args()
    out = ROOT / "results/e2/raw/val" / a.name
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} exists")
    out.mkdir(parents=True)
    cli = {g: VLLMClient(URL[g], timeout=600) for g in (1, 2)}
    R: dict = {"t0": time.time()}
    smp = GpuSampler(out / "gpu1.csv", period_ms=100)
    smp.start()

    def log(sec, **kw):
        print(json.dumps({"section": sec, "t": round(time.time() - R["t0"], 1), **kw}), flush=True)

    # idle
    R["idle"] = {"t0": time.time()}
    time.sleep(20)
    R["idle"]["t1"] = time.time()
    log("idle")

    # parity
    par = {}
    for g in (1, 2):
        m = cli[g].metrics_text()
        par[g] = {"cache_config_info": next((x for x in m.splitlines() if x.startswith("vllm:cache_config_info")), ""),
                  "models": httpx.get(URL[g] + "/v1/models").json()["data"][0]["id"],
                  "version": httpx.get(URL[g] + "/version").json(),
                  "tok_chat": cli[g].tokenize(msgs_for(300, 1)),
                  "tok_task": cli[g].tokenize([{"role": "user", "content": synthetic_task(800, 7, n_docs=4)["documents"]}])}
    R["parity"] = {g: {k: v for k, v in p.items() if not k.startswith("tok")} for g, p in par.items()}
    R["parity"]["tokenize_identical"] = (par[1]["tok_chat"] == par[2]["tok_chat"]
                                         and par[1]["tok_task"] == par[2]["tok_task"])
    R["parity"]["n_tok"] = [len(par[1]["tok_chat"]), len(par[1]["tok_task"])]
    log("parity", ok=R["parity"]["tokenize_identical"])

    # reset + accounting
    rs, acc = {}, {}
    for g in (1, 2):
        c = cli[g]
        c.reset_prefix_cache()
        m = msgs_for(800, 11)
        x1 = c.chat(m, 8)
        x2 = c.chat(m, 8)
        c.reset_prefix_cache()
        x3 = c.chat(m, 8)
        rs[g] = {"first": x1.cached_tokens, "repeat": x2.cached_tokens, "after_reset": x3.cached_tokens,
                 "prompt": x1.prompt_tokens}
        c.reset_prefix_cache()
        m0 = parse(c.metrics_text())
        cached = 0
        for i in range(6):
            y = c.chat(msgs_for(400 + 100 * (i % 3), 20 + i % 3), 4)
            cached += y.cached_tokens or 0
        m1 = parse(c.metrics_text())
        acc[g] = {"client_cached": cached, "server_cache_hit": m1.get(LH, 0) - m0.get(LH, 0)}
    R["reset"], R["account"] = rs, acc
    log("reset", r=rs, acc=acc)

    # prefill calibration
    pre = {}
    for g in (1, 2):
        pre[g] = {}
        for words in (400, 1600, 2400):
            ttfts, n = [], None
            for rep in range(5):
                cli[g].reset_prefix_cache()
                time.sleep(0.2)
                x = cli[g].chat(msgs_for(words, 100 + rep), 1, fixed_output=True)
                ttfts.append(x.ttft_ms)
                n = x.prompt_tokens
            pre[g][words] = {"prompt_tokens": n, "ttft_ms_median": st.median(ttfts), "ttft_ms": ttfts}
    R["prefill"] = pre
    log("prefill", p={g: {w: round(v["ttft_ms_median"], 1) for w, v in d.items()} for g, d in pre.items()})

    # decode step vs batch
    dec = {}
    for g in (1, 2):
        dec[g] = {}
        for b in (1, 2, 4, 8, 16):
            steps = []
            for rep in range(3):
                cli[g].reset_prefix_cache()
                time.sleep(0.2)
                with ThreadPoolExecutor(b) as ex:
                    xs = list(ex.map(lambda i, rep=rep, g=g: cli[g].chat(msgs_for(150, 500 + rep * 50 + i), 256,
                                                                    fixed_output=True), range(b)))
                steps += [(x.t_end - x.t_first) / (x.completion_tokens - 1) * 1000 for x in xs if x.status == "ok"]
            dec[g][b] = {"step_ms_median": st.median(steps), "n": len(steps)}
        base = dec[g][1]["step_ms_median"]
        for b in dec[g]:
            dec[g][b]["s"] = dec[g][b]["step_ms_median"] / base
    R["decode"] = dec
    log("decode", s={g: {b: round(v["s"], 3) for b, v in d.items()} for g, d in dec.items()},
        step1={g: round(d[1]["step_ms_median"], 2) for g, d in dec.items()})

    # network
    net = {}
    with httpx.Client() as h:
        for g in (1, 2):
            hl, tl = [], []
            for _ in range(60):
                t = time.perf_counter()
                h.get(URL[g] + "/health")
                hl.append((time.perf_counter() - t) * 1000)
            body = {"model": "Qwen/Qwen2.5-7B-Instruct", "prompt": "hello " * 2000}
            for _ in range(30):
                t = time.perf_counter()
                h.post(URL[g] + "/tokenize", json=body)
                tl.append((time.perf_counter() - t) * 1000)
            net[g] = {"health_ms_p50": st.median(hl), "health_ms_max": max(hl), "tokenize2k_ms_p50": st.median(tl)}
    R["network"] = net
    log("network", n=net)

    # plumbing + determinism
    plumb = []
    for cname in ("T1_light", "T2k4_heavy", "T3n4_light", "T4k4n2_heavy", "MRk4_prefill"):
        c = BY_NAME[cname]
        task, sl = tasks_for(c, 9001, None)[0]
        for pl in c.placements:
            for g in (1, 2):
                cli[g].reset_prefix_cache()
            time.sleep(0.2)
            wf = Workflow(cli, c, task, pl, {"cell": cname, "placement": pl, "stage": "V01"}, sl)
            res = wf.run()
            ok = {x["node"]: x["gpu"] for x in wf.ledger} == assign(c.topo, pl, c.k, c.n, list(c.E))
            plumb.append({"cell": cname, "placement": pl, "gpu_rule_ok": ok, "wall_s": res["wall_s"],
                          "uncached": {g: v["uncached"] for g, v in res["per_gpu"].items()},
                          "outputs": sum(x["output_tokens"] or 0 for x in wf.ledger)})
            with (out / "plumbing_ledger.jsonl").open("a") as f:
                for x in wf.ledger:
                    f.write(json.dumps(x) + "\n")
    R["plumbing"] = plumb
    log("plumbing", ok=all(p["gpu_rule_ok"] for p in plumb))
    det = []
    c = BY_NAME["T2k4_heavy"]
    task, sl = tasks_for(c, 9002, None)[0]
    for pl in ("B1G1", "B1G1", "B1G2", "B1G2"):
        for g in (1, 2):
            cli[g].reset_prefix_cache()
        time.sleep(0.2)
        wf = Workflow(cli, c, task, pl, {"stage": "V01-det"}, sl)
        res = wf.run()
        det.append({"placement": pl, "wall_s": res["wall_s"], "texts": {k: v for k, v in sorted(wf.nodes.items())},
                    "uncached": {g: v["uncached"] for g, v in res["per_gpu"].items()}})
    same = lambda i, j: det[i]["texts"] == det[j]["texts"]
    R["determinism"] = {"g1_repeat_identical": same(0, 1), "g2_repeat_identical": same(2, 3),
                        "g1_vs_g2_identical": same(0, 2),
                        "g1_vs_g2_nodes_identical": sum(det[0]["texts"][k] == det[2]["texts"][k] for k in det[0]["texts"]),
                        "n_nodes": len(det[0]["texts"]),
                        "uncached": [d["uncached"] for d in det], "wall_s": [d["wall_s"] for d in det]}
    log("determinism", d={k: v for k, v in R["determinism"].items() if k != "uncached"})
    smp.stop()
    R["t1"] = time.time()
    (out / "v01.json").write_text(json.dumps(R, indent=1, default=str))
    print(json.dumps({"done": True, "wall_s": round(R["t1"] - R["t0"], 1)}))


if __name__ == "__main__":
    main()
