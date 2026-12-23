#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

HOST="${VSTEP_HOST:-127.0.0.1}"
PORT="${VSTEP_PORT:-8000}"

if [ ! -x ".venv/bin/uvicorn" ]; then
  echo "Lỗi: Chưa tìm thấy .venv/bin/uvicorn. Hãy tạo môi trường ảo và cài requirements.txt trước."
  exit 1
fi

if [ "${VSTEP_GROUP_MODE:-false}" = "true" ] || [ "${VSTEP_GROUP_MODE:-0}" = "1" ]; then
  if [ -z "${VSTEP_ADMIN_PASSWORD:-}" ] || [ "${#VSTEP_ADMIN_PASSWORD}" -lt 8 ]; then
    echo "Lỗi: VSTEP_GROUP_MODE=true yêu cầu VSTEP_ADMIN_PASSWORD dài tối thiểu 8 ký tự."
    echo "Ví dụ:"
    echo "  VSTEP_GROUP_MODE=true VSTEP_ADMIN_PASSWORD='mat_khau_manh_it_nhat_8_ky_tu' ./start.sh"
    exit 1
  fi
  echo "Khởi động VSTEP Local Exam Simulator ở CHẾ ĐỘ NHÓM KÍN (http://${HOST}:${PORT}, quản trị: /admin.html)"
else
  echo "Khởi động VSTEP Local Exam Simulator ở CHẾ ĐỘ CÁ NHÂN (http://${HOST}:${PORT})"
fi

exec .venv/bin/uvicorn backend.main:app --host "$HOST" --port "$PORT"
