@echo off
cd /d %~dp0\..
set UV_SYSTEM_CERTS=true
where uv >nul 2>nul
if %errorlevel%==0 (
  echo [flujo] Creating venv with uv...
  uv venv .venv
  uv pip install -r requirements.txt -p .venv\Scripts\python.exe
) else (
  echo [flujo] uv not found, using system Python...
  py -3 -m venv .venv || python -m venv .venv
  .venv\Scripts\python.exe -m pip install -U pip
  .venv\Scripts\python.exe -m pip install -r requirements.txt
)
echo.
echo [flujo] Optional, NVIDIA GPU acceleration:
echo [flujo]   uv pip install nvidia-cublas-cu12 nvidia-cudnn-cu12 -p .venv\Scripts\python.exe
echo [flujo] Verify with: .venv\Scripts\python.exe scripts\selftest.py
echo [flujo] Then run: Flujo.bat
