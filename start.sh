#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "🚀 OtoKariyer Backend (FastAPI -> http://127.0.0.1:8000) başlatılıyor..."
(
  cd "$ROOT_DIR/backend"
  ./.venv/bin/uvicorn app.main:app --reload --port 8000
) &
BACKEND_PID=$!

echo "🖥️  OtoKariyer Dashboard (React/Vite -> http://localhost:5173) başlatılıyor..."
(
  cd "$ROOT_DIR/frontend"
  npm run dev
) &
FRONTEND_PID=$!

trap 'echo "\n🛑 OtoKariyer kapatılıyor..."; kill $BACKEND_PID $FRONTEND_PID 2>/dev/null || true' INT TERM EXIT

wait
