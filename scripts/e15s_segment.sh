#!/usr/bin/env bash
# Run a sequence of frozen E1.5s manifests, restarting the server into each manifest's serving mode when needed.
#   scripts/e15s_segment.sh B00 B01_cal ...
# Per manifest: (restart if the mode differs) -> commit tracking files -> preflight --live (must pass) -> run_block.
# Stops at the first failure. Never pushes. Logs to results/e1_5s/segment.log.
set -euo pipefail
cd "$(dirname "$0")/.."
LOG=results/e1_5s/segment.log
say() { echo "$(TZ=America/New_York date '+%Y-%m-%d %H:%M:%S ET') $*" | tee -a "$LOG"; }
mode_of() { python3 -c "import json,sys; print(json.load(open('configs/e1_5s/$1.json'))['server'])"; }
live_mode() {
  uv run python - <<'EOF'
import sys; sys.path[:0] = ["src", "scripts"]
from e15s_run_block import live_mode
print(live_mode()[0])
EOF
}
commit() { git add -A && git commit -q -m "$1

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" || true; }

for key in "$@"; do
  want=$(mode_of "$key")
  have=$(live_mode)
  if [[ "$have" != "$want" ]]; then
    say "restart: $have -> $want"
    extra=$(uv run python -c "import sys; sys.path.insert(0,'src'); from e15 import serving; print(serving.serve_ctl_extra('$want'))")
    bash scripts/serve_ctl.sh stop >>"$LOG" 2>&1
    # shellcheck disable=SC2086
    bash scripts/serve_ctl.sh start apc $extra >>"$LOG" 2>&1
    say "restarted into $want: $(tail -1 "$LOG" | cut -c1-200)"
  fi
  commit "E1.5s: tracking before $key"
  pf=$(mktemp)  # outside the repo: preflight P5 requires a clean tree
  if ! uv run python scripts/e15s_preflight.py --mode "$want" --live --samples 1 > "$pf" 2>&1; then
    say "PREFLIGHT FAILED for $key ($want)"; cat "$pf" >> "$LOG"; rm -f "$pf"; exit 2
  fi
  rm -f "$pf"
  commit "E1.5s: preflight PASS ($want) before $key"
  say "start $key ($want)"
  if ! uv run python scripts/e15s_run_block.py "$key" >> "$LOG" 2>&1; then
    say "MANIFEST FAILED $key"; exit 3
  fi
  say "done $key"
  commit "E1.5s: $key complete"
done
say "segment complete: $*"
