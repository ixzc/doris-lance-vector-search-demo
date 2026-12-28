#!/usr/bin/env bash
# Record both demo videos. Prerequisites:
#   - stack up: docker compose up -d fe be && dataset built + catalog created
#   - mysql client, vhs (brew install vhs), python3 + playwright, ffmpeg
set -euo pipefail
cd "$(dirname "$0")/.."

echo "==> preparing terminal demo SQL"
bash demo-scripts/prepare_terminal_demo.sh

echo "==> recording terminal demo (vhs)"
vhs demo-scripts/terminal.tape

echo "==> recording web UI demo (playwright)"
python3 demo-scripts/record_ui.py "${APP_URL:-http://localhost:8080}"

echo "==> recording hybrid search demo (playwright)"
python3 demo-scripts/record_hybrid.py "${APP_URL:-http://localhost:8080}"

echo "==> done:"
ls -lh assets/*.mp4 assets/*.gif 2>/dev/null || true
