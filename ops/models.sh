#!/bin/sh
# The client runs in an ephemeral container. The server retains the weights.
set -eu
ensure_model() {
    if ollama show "$1" >/dev/null 2>&1; then
        printf 'Модель %s уже загружена.\n' "$1"
        return
    fi
    printf 'Загрузка модели %s…\n' "$1"
    ollama pull "$1"
    ollama show "$1" >/dev/null
}

ensure_model "$EMBED_MODEL"
if [ -z "${VLLM_URL:-}" ]; then
    ensure_model "$LLM_MODEL"
fi
