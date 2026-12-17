@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv" (
    echo [1/3] 建立 Python 虛擬環境...
    python -m venv .venv
)

echo [2/3] 安裝 / 檢查相依套件...
call .venv\Scripts\activate.bat
pip install -q -r requirements.txt

echo [3/3] 啟動台股每日重點戰情室 (http://localhost:8000)...
start "" http://localhost:8000
python run.py serve --host 127.0.0.1 --port 8000
pause
