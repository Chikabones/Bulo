@echo off
chcp 65001 >nul
REM ==== Запуск BULO B2B в один клик (Windows) ====
cd /d "%~dp0"

if not exist .venv (
  echo Создаю виртуальное окружение...
  python -m venv .venv
  .venv\Scripts\python.exe -m pip install --upgrade pip
  .venv\Scripts\python.exe -m pip install -r requirements.txt
)

REM Миграции + демо-данные (если база пустая)
.venv\Scripts\python.exe seed.py

echo.
echo Открывайте: http://127.0.0.1:8000
.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
