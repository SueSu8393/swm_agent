@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%~dp0"
set "PHANTOM_PORT=8010"
if exist ".venv\Scripts\python.exe" (
  set "PY=.venv\Scripts\python.exe"
) else (
  set "PY=python"
)
echo [魔方幻影] http://127.0.0.1:8010
"%PY%" -m uvicorn app.main:app --host 127.0.0.1 --port 8010 %*
