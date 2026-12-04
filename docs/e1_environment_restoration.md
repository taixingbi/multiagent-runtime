# E1 Environment Restoration Report

**Result: the original serving configuration of gpu-node-1 was restored on 2026-12-04 at 15:58:01 ET and verified.**

| Item | Original (recorded 10:36 ET, `results/e1/state.json`) | Restored (15:58 ET) | Match |
|---|---|---|---|
| Command | `vllm serve Qwen/Qwen2.5-7B-Instruct --host 0.0.0.0 --port 8000 --dtype float16 --max-model-len 4096 --gpu-memory-utilization 0.80 --enable-prefix-caching --enable-prompt-tokens-details` | identical, token for token (`ps`) | yes |
| Interpreter | `/home/tb/miniconda3/envs/vllm/bin/python3.11` | same | yes |
| Environment | `CUDA_VISIBLE_DEVICES=0`, `VLLM_SERVER_DEV_MODE=1` | same (`/proc/<pid>/environ`) | yes |
| vLLM non-default args | prompt-token details, fp16, max len 4096, gpu-mem 0.8, prefix caching on | identical dict in the log | yes |
| vLLM version | 0.17.1 | 0.17.1 | yes |
| KV pool | 4,662 blocks (74,592 tokens) | 4,662 blocks | yes |
| GPU memory in use | 20,207 MiB | 20,205 MiB | within 2 MiB |
| Log | `~/vllm.log` | appended to `~/vllm.log` | yes |
| Process | pid 455271, started 2026-11-21 | pid 1835, started 2026-12-04 15:57:36 | new process, as any restart requires |

## Serving changes made during E1

| ET | Action |
|---|---|
| 15:13:42 | original server stopped (SIGINT, clean shutdown) after idle-check: 0 running, 0 waiting, no external occupant |
| 15:16:24–15:16:47 | E1 server started with `--no-enable-prefix-caching`, all else identical (E-D14) |
| 15:27–15:44 | no-cache arms (B02 noapc, B04, B06 noapc) |
| 15:47:02 | E1 server stopped (clean shutdown) |
| 15:47:10 | first restore: identical arguments but two flags in a different order. Replaced for an exact match. |
| 15:57:36–15:58:01 | exact original command restored; preflight P1–P5 pass, `args_match: True` |

No drivers, OS settings, network configuration, model files or vLLM source were changed. gpu-node-2 and AWS were never used. E1 files on the node are limited to `~/e1_runner/` (code, task data and run outputs for node-local measurement, E-D11) and `~/vllm_e1_*.log`. Neither affects serving, and both can be deleted.

`serve_ctl.sh` defects found and fixed during the restart and restore: idle-check aborting under pipefail; remote `pgrep` self-matches; stop targeting the launcher shell instead of the Python process; SSH sessions held open by the launched server (now launched detached with `ssh -f`); restore flag order. See E-D14 and E-D15.
