#!/usr/bin/env bash
set -euo pipefail

if command -v ollama >/dev/null 2>&1; then
  OLLAMA_BIN="$(command -v ollama)"
elif [ -x "$HOME/.local/bin/ollama" ]; then
  OLLAMA_BIN="$HOME/.local/bin/ollama"
else
  echo "Lỗi: Chưa tìm thấy tệp chạy ollama trong PATH hoặc $HOME/.local/bin/ollama."
  exit 1
fi

export CUDA_VISIBLE_DEVICES=""
export OLLAMA_HOST="127.0.0.1:11434"
export OLLAMA_NUM_PARALLEL="1"
# Giới hạn số luồng OpenMP/CPU để tránh Ollama tự mở rộng quá 4 luồng khi xử lý prompt dài
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-4}"
export OPENBLAS_NUM_THREADS="${OPENBLAS_NUM_THREADS:-4}"

echo "Khởi chạy Ollama THUẦN CPU (CUDA_VISIBLE_DEVICES=\"\", OLLAMA_NUM_PARALLEL=1, OMP_NUM_THREADS=${OMP_NUM_THREADS}) tại http://${OLLAMA_HOST}"
echo "Binary: ${OLLAMA_BIN}"

exec "$OLLAMA_BIN" serve
