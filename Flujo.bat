@echo off
rem Launches flujo in the background: no console, just the tray icon.
rem Status lines go to flujo.log — use FlujoConsole.bat to watch them live.
cd /d %~dp0
if not exist ".venv\Scripts\pythonw.exe" (
  echo [flujo] No .venv found. Run scripts\setup.bat first.
  pause
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" -m flujo %*
