#!/usr/bin/env bash
# Container entrypoint: start Ollama, make sure the models exist, start the app,
# then index anything in data/ (the free Hugging Face disk is wiped on restart).
set -euo pipefail

LLM="${ISAII_LLM_MODEL:-qwen2.5:3b}"
EMB="${ISAII_EMBEDDING_MODEL:-nomic-embed-text}"
PORT="${PORT:-7860}"

echo "[start] starting Ollama"
ollama serve > /tmp/ollama.log 2>&1 &

for i in $(seq 1 60); do
  if curl -sf http://127.0.0.1:11434/api/tags > /dev/null; then break; fi
  sleep 1
done
if ! curl -sf http://127.0.0.1:11434/api/tags > /dev/null; then
  echo "[start] Ollama did not start. Log:"; cat /tmp/ollama.log; exit 1
fi

# Models are normally baked into the image. If not (PULL_MODELS=0), download now.
for model in "$LLM" "$EMB"; do
  if ! ollama show "$model" > /dev/null 2>&1; then
    echo "[start] model $model not in image, pulling it (first start only)"
    ollama pull "$model" || echo "[start] WARNING: could not pull $model; the app will report it as missing"
  fi
done

# Index files shipped in data/ once the API is up (runs in the background).
if find /app/data -maxdepth 1 -type f \( -name '*.pdf' -o -name '*.docx' -o -name '*.txt' -o -name '*.md' \) | grep -q .; then
  (
    for i in $(seq 1 120); do
      curl -sf "http://127.0.0.1:${PORT}/health" > /dev/null && break; sleep 1
    done
    echo "[start] indexing data/ folder"
    curl -s -X POST "http://127.0.0.1:${PORT}/ingest" > /tmp/ingest.json || true
    echo "[start] data/ indexing finished: $(head -c 300 /tmp/ingest.json)"
  ) &
fi

echo "[start] starting app on port ${PORT}"
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT}"
