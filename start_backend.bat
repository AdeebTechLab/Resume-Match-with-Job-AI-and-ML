@echo off
cd /d "%~dp0backend"
if not exist .venv\Scripts\python.exe python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
if errorlevel 1 pause & exit /b 1
.venv\Scripts\python -m uvicorn api:app --host 127.0.0.1 --port 8000
pause
