# Isaii Intelligence: single container with the FastAPI app + Ollama (CPU).
# Built for Hugging Face Docker Spaces (port 7860, runs as uid 1000) but works
# with plain `docker run` too.
#
#   docker build -t isaii .
#   docker run -p 7860:7860 isaii
#
# Build args:
#   PULL_MODELS=1 (default) downloads qwen2.5:3b + nomic-embed-text into the
#   image, so restarts are fast. Use 0 to skip; start.sh then downloads them
#   on first start instead.

ARG OLLAMA_VERSION=0.40.22
FROM ollama/ollama:${OLLAMA_VERSION} AS ollama

FROM ubuntu:24.04

ARG PULL_MODELS=1
ARG LLM_MODEL=qwen2.5:3b
ARG EMBEDDING_MODEL=nomic-embed-text

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PATH=/opt/venv/bin:$PATH \
    OLLAMA_MODELS=/opt/ollama/models \
    OLLAMA_HOST=127.0.0.1:11434 \
    OLLAMA_NOPRUNE=1 \
    TIKTOKEN_CACHE_DIR=/opt/tiktoken \
    HOME=/home/ubuntu \
    ISAII_LLM_MODEL=${LLM_MODEL} \
    ISAII_EMBEDDING_MODEL=${EMBEDDING_MODEL} \
    ISAII_CHROMA_DIR=/home/ubuntu/data/chroma_db \
    ISAII_KNOWLEDGE_DIR=/app/data \
    ISAII_LLM_TIMEOUT_SECONDS=300 \
    ISAII_FRAME_ANCESTORS=https://huggingface.co \
    PORT=7860

RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-venv ca-certificates curl \
 && rm -rf /var/lib/apt/lists/*

# Ollama: the binary plus only its CPU libraries (the image's CUDA/Vulkan folders
# are several GB and useless without a GPU).
COPY --from=ollama /usr/bin/ollama /usr/bin/ollama
COPY --from=ollama /usr/lib/ollama/*.so* /usr/lib/ollama/llama-server /usr/lib/ollama/llama-quantize /usr/lib/ollama/

WORKDIR /app
COPY requirements.txt .
RUN python3 -m venv /opt/venv && pip install --upgrade pip && pip install -r requirements.txt

# Cache the tiktoken encoding so token counts work offline (non-fatal if it fails).
RUN mkdir -p /opt/tiktoken \
 && (python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')" || echo "tiktoken cache skipped") \
 && chmod -R a+rX /opt/tiktoken

# Bake the models into the image (needs internet during the build).
RUN set -e; mkdir -p /opt/ollama/models; \
    if [ "$PULL_MODELS" = "1" ]; then \
      ollama serve >/tmp/ollama-build.log 2>&1 & pid=$!; \
      for i in $(seq 1 60); do curl -sf http://127.0.0.1:11434/api/tags >/dev/null && break; sleep 1; done; \
      ollama pull "$LLM_MODEL"; \
      ollama pull "$EMBEDDING_MODEL"; \
      kill "$pid"; \
    fi; \
    chown -R 1000:1000 /opt/ollama

COPY --chown=1000:1000 app ./app
COPY --chown=1000:1000 frontend ./frontend
COPY --chown=1000:1000 data ./data
COPY --chown=1000:1000 deploy/start.sh ./start.sh
RUN chmod +x start.sh && mkdir -p /home/ubuntu/data && chown -R 1000:1000 /home/ubuntu /app

USER 1000
EXPOSE 7860
CMD ["./start.sh"]
