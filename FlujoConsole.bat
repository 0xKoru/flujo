@echo off
rem Debug launcher: same app, but with a console showing live status lines.
cd /d %~dp0
if not exist ".venv\Scripts\python.exe" (
  echo [flujo] No .venv found. Run scripts\setup.bat first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m flujo %*
