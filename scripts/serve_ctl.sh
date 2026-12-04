#!/usr/bin/env bash
# Controlled restarts of the dedicated vLLM service on gpu-node-1 for E1 (run locally; acts via ssh).
#   serve_ctl.sh status | idle-check | stop | start <apc|noapc> [extra vllm args...] | restore
# The start command is the ORIGINAL recorded command (results/e1/state.json) with only the prefix-caching flag
# and explicitly listed extra args changed. `restore` relaunches the exact original command.
# Refuses to stop if requests are running/waiting or an external occupant (configs/gpu_external_occupancy.json) is active.
set -euo pipefail
H=gpu-node-1
ENVBIN=/home/tb/miniconda3/envs/vllm/bin
BASE="Qwen/Qwen2.5-7B-Instruct --host 0.0.0.0 --port 8000 --dtype float16 --max-model-len 4096 --gpu-memory-utilization 0.80 --enable-prompt-tokens-details"
# exact recorded original command (results/e1/state.json), token order included
ORIG="Qwen/Qwen2.5-7B-Instruct --host 0.0.0.0 --port 8000 --dtype float16 --max-model-len 4096 --gpu-memory-utilization 0.80 --enable-prefix-caching --enable-prompt-tokens-details"
r() { ssh -o BatchMode=yes "$H" "$@"; }
rf() { ssh -f -n -o BatchMode=yes "$H" "$@"; }  # detached launch: never holds the session open

idle_check() {
  local m; m=$(r 'curl -s localhost:8000/metrics' || true)
  local run wait; run=$(echo "$m" | awk '/^vllm:num_requests_running/{s+=$2} END{print s+0}')
  wait=$(echo "$m" | awk '/^vllm:num_requests_waiting/{s+=$2} END{print s+0}')
  local pat; pat=$(python3 -c 'import json,sys; print("|".join(o["local_process_pattern"] for o in json.load(open(sys.argv[1]))["occupants"]) or "^$")' "$(dirname "$0")/../configs/gpu_external_occupancy.json")
  local ext; ext=$( { pgrep -fl "$pat" || true; } | { grep -v -e serve_ctl -e pgrep || true; } | wc -l | tr -d ' ')
  echo "running=$run waiting=$wait external_occupant_procs=$ext"
  [[ "$run" == "0" && "$wait" == "0" && "$ext" == "0" ]]
}

stop() {
  idle_check || { echo "REFUSED: node busy"; exit 3; }
  r 'pid=$(pgrep -f "^[^ ]*python[0-9.]* [^ ]*vllm serve Qwen/Qwen2.5-7B-Instruct" | head -1); [ -n "$pid" ] && kill -INT $pid; for i in $(seq 1 60); do ss -ltn | grep -q ":8000 " || exit 0; sleep 2; done; echo "still running"; exit 4'
  r 'nvidia-smi --query-gpu=memory.used --format=csv,noheader'
}

start() {
  local mode=$1; shift
  local flag; [[ $mode == apc ]] && flag=--enable-prefix-caching || flag=--no-enable-prefix-caching
  r "ss -ltn | grep -q ':8000 ' && { echo 'already running (port 8000 in use)'; exit 5; }; true"
  rf "source ~/miniconda3/etc/profile.d/conda.sh && conda activate vllm && setsid nohup env CUDA_VISIBLE_DEVICES=0 VLLM_SERVER_DEV_MODE=1 $ENVBIN/vllm serve $BASE $flag $* > ~/vllm_e1_\$(date +%Y%m%dT%H%M%S).log 2>&1 < /dev/null & echo started"
  for i in $(seq 1 90); do r 'curl -sf localhost:8000/v1/models >/dev/null' && { echo ready; r "grep -hE 'non-default args|GPU KV cache size' \$(ls -t ~/vllm_e1_*.log | head -1) | tail -2 | cut -c1-400"; return 0; }; sleep 4; done
  echo "not ready"; exit 6
}

restore() {
  r "ss -ltn | grep -q ':8000 ' && { echo 'running; stop first'; exit 5; }; true"
  rf "source ~/miniconda3/etc/profile.d/conda.sh && conda activate vllm && setsid nohup env CUDA_VISIBLE_DEVICES=0 VLLM_SERVER_DEV_MODE=1 $ENVBIN/vllm serve $ORIG >> ~/vllm.log 2>&1 < /dev/null & echo started-original"
  for i in $(seq 1 90); do r 'curl -sf localhost:8000/v1/models >/dev/null' && { echo ready; return 0; }; sleep 4; done
  exit 6
}

case "${1:-status}" in
  status) r "ps -eo pid,etime,args | grep '[v]llm serve' | cut -c1-300; nvidia-smi --query-gpu=utilization.gpu,memory.used --format=csv,noheader" ;;
  idle-check) idle_check ;;
  stop) stop ;;
  start) shift; start "$@" ;;
  restore) restore ;;
esac
