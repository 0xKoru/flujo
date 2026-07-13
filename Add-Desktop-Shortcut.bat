@echo off
rem Double-click to put a Flujo icon on your Desktop.
cd /d %~dp0
powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\install_shortcut.ps1"
echo.
pause
