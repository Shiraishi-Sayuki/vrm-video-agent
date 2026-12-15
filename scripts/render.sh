#!/usr/bin/env bash
# Convenience wrapper: full pipeline for a screenplay.
#   scripts/render.sh examples/screenplay.yaml [outdir]
set -euo pipefail
cd "$(dirname "$0")/.."

SCREENPLAY="${1:?usage: render.sh <screenplay.yaml> [outdir]}"
OUT="${2:-}"

# renderer bundles + playwright browser (idempotent)
if [ ! -f web/dist/bundle.js ] || [ ! -f web/dist/driver.bundle.mjs ]; then
  echo "[render.sh] building web renderer..."
  npm --prefix web install
  npm --prefix web run build
fi
if ! python3 -c "import playwright" 2>/dev/null; then
  echo "[render.sh] installing playwright..."
  pip install playwright
  python3 -m playwright install chromium
fi

# shellcheck disable=SC2086
if [ -n "$OUT" ]; then
  exec vrm-video build "$SCREENPLAY" -o "$OUT"
else
  exec vrm-video build "$SCREENPLAY"
fi
