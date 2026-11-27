@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" "scripts\run_app.py" %*
) else (
  python "scripts\run_app.py" %*
)
if errorlevel 1 pause
