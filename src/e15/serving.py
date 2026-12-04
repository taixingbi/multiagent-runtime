"""E1.5 serving configurations (protocol section 7). Each is the original recorded command plus listed extra args;
`S-orig` is the exact original. Used by scripts/e15_preflight.py (args check) and scripts/e15_run_block.py
(mode check) and passed to scripts/serve_ctl.sh start apc <extra args> for controlled restarts."""

from __future__ import annotations

import json

ORIG = ("Qwen/Qwen2.5-7B-Instruct --host 0.0.0.0 --port 8000 --dtype float16 --max-model-len 4096 "
        "--gpu-memory-utilization 0.80 --enable-prefix-caching --enable-prompt-tokens-details")
KV_EVENTS = json.dumps({"enable_kv_cache_events": True, "publisher": "zmq", "endpoint": "tcp://127.0.0.1:5557"},
                       separators=(",", ":"))
OBS = ["--kv-cache-metrics", "--kv-events-config", KV_EVENTS]
POOL_BLOCKS = 4662  # E1 B02: 74,592 tokens at util 0.80

MODES: dict[str, list[str]] = {
    "S-orig": [],
    "S-obs": OBS,
    "S-cap-050": [*OBS, "--num-gpu-blocks-override", str(POOL_BLOCKS // 2)],  # 2,331 blocks
    "S-cap-075": [*OBS, "--num-gpu-blocks-override", str(round(POOL_BLOCKS * 0.75))],  # 3,496 blocks
    "S-cap-hi": [*OBS, "--gpu-memory-utilization", "0.90"],  # whatever fits (~1.45x); actual blocks recorded per run
}


def expected_args(mode: str) -> list[str]:
    return ORIG.split() + MODES[mode]


def matches(mode: str, running_args: list[str]) -> bool:
    """Multiset comparison: serve_ctl places the prefix-caching flag after BASE, so token order differs from ORIG."""
    return sorted(running_args) == sorted(expected_args(mode))


def serve_ctl_extra(mode: str) -> str:
    """Extra args as a shell string for serve_ctl.sh (JSON single-quoted so the remote shell keeps it intact)."""
    return " ".join(f"'{x}'" if x.startswith("{") else x for x in MODES[mode])


def detect(running_args: list[str]) -> str | None:
    return next((m for m in MODES if matches(m, running_args)), None)
