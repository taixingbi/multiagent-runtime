#!/usr/bin/env bash
# Run a sequence of frozen E1.6 manifests on the live server. E1.6 never restarts the server (T16-D03): if the live
# serving mode differs from a manifest's, the segment stops.
#   scripts/e16_segment.sh B00 X01 ...
# Per manifest: check mode -> commit tracking files -> preflight --live (must pass) -> run_block.
# Stops at the first failure. Never pushes. Logs to results/e1_6/segment.log.
set -euo pipefail
cd "$(dirname "$0")/.."
LOG=results/e1_6/segment.log
say() { echo "$(TZ=America/New_York date '+%Y-%m-%d %H:%M:%S ET') $*" | tee -a "$LOG"; }
mode_of() { python3 -c "import json,sys; print(json.load(open('configs/e1_6/$1.json'))['server'])"; }
live_mode() {
  uv run python - <<'EOF'
import sys; sys.path[:0] = ["src", "scripts"]
from e16_run_block import live_mode
print(live_mode()[0])
EOF
}
commit() { git add -A && git commit -q -m "$1

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" || true; }

for key in "$@"; do
  want=$(mode_of "$key")
  have=$(live_mode)
  if [[ "$have" != "$want" ]]; then
    say "SERVING MODE MISMATCH for $key: live $have, manifest $want; E1.6 does not restart; stopping"; exit 4
  fi
  commit "E1.6 (topology): tracking before $key"
  pf=$(mktemp)  # outside the repo: preflight P5 requires a clean tree
  if ! uv run python scripts/e16_preflight.py --mode "$want" --live --samples 1 > "$pf" 2>&1; then
    say "PREFLIGHT FAILED for $key ($want)"; cat "$pf" >> "$LOG"; rm -f "$pf"; exit 2
  fi
  rm -f "$pf"
  commit "E1.6 (topology): preflight PASS ($want) before $key"
  say "start $key ($want)"
  if ! uv run python scripts/e16_run_block.py "$key" >> "$LOG" 2>&1; then
    say "MANIFEST FAILED $key"; exit 3
  fi
  say "done $key"
  commit "E1.6 (topology): $key complete"
done
say "segment complete: $*"
