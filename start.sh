#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -d ".venv" ]; then
  echo "[1/3] 建立 Python 虛擬環境..."
  python3 -m venv .venv
fi

echo "[2/3] 安裝 / 檢查相依套件..."
source .venv/bin/activate
pip install -q -r requirements.txt

echo "[3/3] 啟動台股每日重點戰情室 (http://localhost:8000)..."
if command -v open >/dev/null 2>&1; then
  (sleep 2 && open "http://localhost:8000") &
elif command -v xdg-open >/dev/null 2>&1; then
  (sleep 2 && xdg-open "http://localhost:8000") &
fi

python3 run.py serve --host 127.0.0.1 --port 8000
