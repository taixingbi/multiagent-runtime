# E1 Decisions

- **E-D01 (2026-12-04 10:40 ET).** E1 GPU blocks (B02, B04–B07) are deferred until MultiAgentFailBench P16.1 releases gpu-node-1. The authorization forbids interrupting unrelated experiments and allows restarts only when the node is not serving unrelated workloads. CPU blocks (B01, B03, simulator parts of B08) proceed now.
- **E-D02.** E1 reuses the existing serving deployment and the client approach of `vllm-serving-wired` (`cached_tokens` from `prompt_tokens_details`, `/reset_prefix_cache` in dev mode). It does not build new serving infrastructure.
- **E-D03.** The no-cache baseline (B04) is a controlled restart of the same command without `--enable-prefix-caching`, and with `--no-enable-prefix-caching` if the flag is accepted by 0.17.1. All other args stay identical. The original command is restored after E1 (see `results/e1/state.json`).
