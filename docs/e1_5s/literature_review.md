# E1.5s Literature Review: Admission Control, Adaptive Budgets, Workload Shift and Observability

Written 2026-12-05 (P0). It extends `docs/e1_5/literature_review.md` (MARS, Basin, WAIT, Service-Induced Congestion, QLM, Continuum, Scheduling the Unschedulable, VTC), which is not repeated here.

**Reading depth.** Each entry is tagged:

- **[FT]:** full text read directly (HTML), at least through the method and setup sections;
- **[FT+S]:** the early sections were read verbatim; later sections (results, appendices) come from an automated extractor's summary and are less certain;
- **[ABS]:** abstract only;
- **[SNIP]:** search-result snippet only, not verified.

Numbers are the authors' own claims. Every arXiv paper here is a preprint unless a venue is stated.

**Search scope.** About 6 web searches and 11 papers opened, on 2026-12-05. This is a focused review, not a systematic one: venues (OSDI, SOSP, NSDI, EuroSys, MLSys) were not searched individually. The search should be repeated before any novelty claim is published.

## 1. Agent-level admission control

| Work | Source | Setting | Controller and signals | Shift / dynamics evaluated | Information regimes compared |
|---|---|---|---|---|---|
| **CONCUR** | Chen et al. (10 authors), arXiv 2601.22705 v1, 30 Jan 2026; HTML title "Concur: Proactive Agent-Level Admission Control for Efficient Agentic Batch Inference" [FT+S] | SGLang (and HiCache), Qwen3-32B and DeepSeek-V3, H100; offline large-batch agentic inference | Middleware between agent framework and engine. **AIMD on engine KV usage U and cache hit rate H** (+α when U < U_low; ×β when U > U_high and H < H_thresh), with agent-level admit/pause/resume | Not found: no within-run workload shift test | No: engine signals only; no latency-only or client-side controller |
| **Serving Agentic Robot Fleets** | He (1 author), arXiv 2611.01404 v1, 1 Nov 2026 [FT+S] | **vLLM 0.17.1 with APC** (same engine version as ours), Qwen3.6-27B TP=4, H800 | Static active-episode cap K (primary); a CONCUR-inspired AIMD heuristic reading KV usage, prefix hits and queue depth every 30 s | **Yes, partly:** transient overload and retraction, cold start, ramp up and down, drain (per the extractor). Reported AIMD made 0 decreases in 80 control records | No |
| HEAR protocol | Zhao et al. (7), arXiv 2610.06597 v1, Oct 2026 [FT+S] | vLLM 0.26.0 and others; Qwen3-8B, GLM-4.7-Flash; LangGraph agents | Harness sends intent (roles, dependencies, expected reuse); engine returns state (reusable prefix blocks, queue, capacity) | Static load levels 50/75/100% only | **Partly:** the authors say intent helps only when combined with live engine state under overload, but there is no intent-only vs state-only ablation |
| PackServe | Tan et al. (7), arXiv 2609.33224 v1, Sep 2026 [FT+S] | SGLang, 64× H20, production >1,000 GPUs | Gateway-side prefix tree estimates reuse, KV-aware admission, TPOT filtering | Trace replay; no injected shifts | No |

## 2. Adaptive budgets and adaptation to drift

| Work | Source | What adapts, from which signal | Drift evaluated | Baselines |
|---|---|---|---|---|
| **P-PAS** | Sämann (1), arXiv 2608.15171 v2, Oct 2026 [FT+S] | vLLM's scheduler token budget (`max_num_batched_tokens`) switches between two endpoints, driven by **engine-internal** prefill and decode pressure | **Arrival-rate bursts within a run** (10 s phases, burst 0.4–1.4 req/s), abrupt; prompt and output lengths varied across separate runs. Endpoints were chosen offline on the primary setup and **held fixed in robustness tests** | Fixed budgets 1k–16k; an oracle best-budget. Fixed 2k beats P-PAS at the highest burst |
| DriftSched | Palaniappan (1), arXiv 2606.02982 v2, Jun 2026 [FT+S] | Admission-time token-budget *estimate*, corrected by an EMA bias from observed output lengths | "Drift" means estimate error, not a shift of the workload distribution | FIFO, uncalibrated estimator |
| Robust KV management under output-length uncertainty | Cheng et al. (3), arXiv 2607.16892 v1, Jul 2026 [FT+S] | KV reservation per class via Wasserstein DRO, rolling-horizon re-optimization | **Output-length drift** 1.0–3.0× (simulation; trace-based) | Fixed-quantile reservations |
| Token Window Pacing | Desai et al. (3), arXiv 2610.17689 v1, Oct 2026 [FT+S] | Token-level admission window from ITL, queue depth, batch size, KV occupancy (engine side) | Load levels across runs; no within-run drift | FCFS, RR, priority, static ITL threshold |
| **Cap-and-Track** | Novotny et al. (9, Meta), arXiv 2611.24891 v1, Nov 2026 [FT+S] | Client-side dispatch rate from **HTTP 429 refusals only**: "Track needs only a timely, labeled refusal and no engine metrics" | **Capacity shifts:** a 40% capacity cut is recovered in about 51 decisions (≈13 min); production fleet resizes | Fixed rates, AIMD, no cap, CoDel, token budget (a per-replica token budget gave no clear gain on a generative workload) |
| SGLang adaptive token budget (as reviewed in "Human-less LLM Serving") | arXiv 2606.20577 [SNIP] | Engine target iteration time | A calibration anchored at near-empty start-up batches shrinks the budget under load | — |

## 3. Black-box and client-side scheduling

| Work | Source | Notes |
|---|---|---|
| Scheduling the Unschedulable | Yuan et al., arXiv 2604.06970 (E1.5 review) [ABS + SNIP] | Client-side admit/defer/reject against an opaque API, with coarse output-length priors. Batching, caching and engine scheduling are explicitly unobservable. Not dependency-aware |
| Cap-and-Track | see §2 | Black-box by design; refusals as the only congestion signal |
| NexusSched (two-layer scheduling) | arXiv 2509.23384 [SNIP] | Argues engine-side information is valuable to routing; not a controlled information-regime comparison |

## 4. Workload shift and characterization

| Work | Source | Notes |
|---|---|---|
| From Conversational Chats to Agents: Workload-Dependent Bottleneck Shifts in LLM Serving | Gupta, Teje, Nahrstedt (UIUC MONET); NeurIPS 2026 **MLForSys workshop** [SNIP] | Reports the bottleneck moving from queue ordering to capacity to state reconstruction as workloads change; **closest in spirit to RQ3**. **G-P1 check, 2026-12-07:** no preprint or proceedings text found, only the group's acceptance notice. Not read, and no claim relies on it |
| From LLM Inference to Agentic Workloads (AgentSysBench) | Chang et al. (13; HKUST, Alibaba, ByteDance), arXiv 2608.15127 v1, Aug 2026 [PART: verbatim to §3, rest by summary] | Ten agentic apps; "the dominant component shifts across requests, models, tools, and deployments"; argues for "online, per-request adaptation, not static profiling". It does not evaluate admission control, token budgets or controllers under within-run shifts |
| ServeGen | arXiv 2505.09999 [SNIP] | Production workload shifts are driven by a few top clients and their rate swings |
| Understanding KV Residency in Production Agentic Workloads | Arya et al. (7, Microsoft), arXiv 2610.22863 v1 [ABS] | Context grows from a ~10K to a ~68K median over a Deep Research session; retention policies by trace replay; no admission control |

## 5. Multi-agent workflow resource management

Covered in the E1.5 review: MARS, Basin, Continuum, KVFlow, Pythia, Teola. New here: CONCUR, Robot Fleets, HEAR (§1), and the launch-policy paper arXiv 2611.35172 [SNIP], which characterizes CONCUR as "no cross-agent reuse".

## 6. Answer to the specific question

> Do existing studies already compare fixed-budget, adaptive black-box and telemetry-aware controllers under controlled workload distribution shifts?

**Not in the papers read.**

- **Elements exist separately:**
  - fixed vs adaptive budgets under bursts (P-PAS, engine side);
  - fixed vs adaptive client-side control under capacity shifts (Cap-and-Track, refusal-only, not agentic);
  - AIMD on engine KV signals for agents (CONCUR, no shift test, no black-box comparison);
  - static vs AIMD caps under transient overload on our exact engine version (Robot Fleets, no information-regime comparison);
  - intent plus engine state exchange (HEAR, not ablated by information source).
- **No paper read holds the control logic fixed and varies only the information available** (client-observable vs application structure vs engine KV telemetry) under within-run distribution shifts. Nor does any isolate when engine telemetry adds value beyond client signals.
- **Caveats:**
  - Several result sections were read only via extractor summaries.
  - The NeurIPS 2026 bottleneck-shift paper was seen only as a snippet.
  - Venue proceedings were not searched systematically.

See `novelty_analysis.md` for what follows from this.

## Sources

- https://arxiv.org/abs/2601.22705 · https://arxiv.org/html/2601.22705v1
- https://arxiv.org/abs/2611.01404 · https://arxiv.org/html/2611.01404
- https://arxiv.org/abs/2610.06597 · https://arxiv.org/html/2610.06597v1
- https://arxiv.org/abs/2609.33224 · https://arxiv.org/html/2609.33224v1
- https://arxiv.org/abs/2608.15171 · https://arxiv.org/html/2608.15171v2
- https://arxiv.org/abs/2606.02982 · https://arxiv.org/html/2606.02982v2
- https://arxiv.org/abs/2607.16892 · https://arxiv.org/html/2607.16892v1
- https://arxiv.org/abs/2610.17689 · https://arxiv.org/html/2610.17689v1
- https://arxiv.org/abs/2611.24891 · https://arxiv.org/html/2611.24891v1
- https://arxiv.org/abs/2610.22863
- https://arxiv.org/html/2606.20577v1 · https://arxiv.org/pdf/2611.35172 · https://arxiv.org/html/2509.23384v3 · https://neurips.cc/virtual/2026/178973 · https://arxiv.org/pdf/2505.09999 (snippets only)
