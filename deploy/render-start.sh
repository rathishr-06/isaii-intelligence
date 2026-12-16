#!/usr/bin/env bash
# Render start command. The free plan's disk is wiped whenever the service
# restarts or wakes from sleep, so files committed in data/ are indexed again
# on every start (in the background, once the API is up).
set -euo pipefail
PORT="${PORT:-10000}"

if [ -n "$(find data -maxdepth 1 -type f \( -name '*.pdf' -o -name '*.docx' -o -name '*.txt' -o -name '*.md' \) -print -quit)" ]; then
  (
    for _ in $(seq 1 120); do
      curl -sf "http://127.0.0.1:${PORT}/health" > /dev/null && break; sleep 1
    done
    echo "[start] indexing data/ folder"
    curl -s -X POST "http://127.0.0.1:${PORT}/ingest" | head -c 300 || true
    echo
  ) &
fi

exec python -m uvicorn app.main:app --host 0.0.0.0 --port "$PORT" --proxy-headers --forwarded-allow-ips '*'
