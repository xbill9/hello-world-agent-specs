#!/bin/bash
# Gemma 4 E2B for the local tags: llama.cpp's OpenAI-compatible server on 127.0.0.1:8090, the model_url in specs/hello.yaml.
# The binary, the weights and the threads come from a gemma4-dev rig's tpu.env; RIG picks the one for this machine.
# Sampling is Gemma 4's generation_config (temperature 1.0, top-k 64, top-p 0.95), thinking off.
set -eu
RIG=${RIG:-local-llamacpp-i71360p-2b-q4_0}
ENV=$HOME/gemma4-dev/$RIG/tpu.env
get() { grep "^$1=" "$ENV" | cut -d= -f2- | tr -d '"'; }
exec "$(get LLAMA_SERVER_BIN)" -m "$(get MODEL_PATH)" --alias gemma-4-e2b --host 127.0.0.1 --port "${PORT:-8090}" \
  -ngl "${NGL:-0}" -c "$(get CONTEXT_SIZE)" -t "$(get THREADS)" -tb "$(get THREADS_BATCH)" --parallel 1 \
  --jinja --reasoning off --temp 1.0 --top-k 64 --top-p 0.95
