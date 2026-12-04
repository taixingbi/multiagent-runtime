# E1 plan update — standalone repository (received 2026-12-04 11:02 ET)

Saved verbatim. This update supplements `e1_single_gpu_authorization.md`; it does not replace it.

---

Update the E1 execution plan.

Create a new standalone local repository named `multiagent-runtime`.

This repository will serve as a long-term research platform for multi-agent runtime optimization, KV cache management, resource sharing and distributed GPU scheduling.

Reuse the existing serving infrastructure from:

https://github.com/taixingbi/vllm-serving-wired

Reuse compatible agent workflow components from:

https://github.com/taixingbi/multiagentfailbench

Keep these two source repositories independent and unchanged.

Store all E1 experiment code, protocols, manifests, traces, analysis scripts, reports and future research artifacts in `multiagent-runtime`.

Continue the existing E1 execution plan without changing its scientific scope.

Complete CPU-only preparation while P16.1 is running.

Start GPU experiments only after P16.1 releases gpu-node-1 and all preflight checks pass.

All routine in-scope operations are pre-approved.

Always report progress and actual time consumption after each block, then continue automatically.

Initialize the new repository locally. Do not push to GitHub.

Do not start E2 until separately authorized.

END OF PLAN UPDATE
