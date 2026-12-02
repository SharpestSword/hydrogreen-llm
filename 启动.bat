@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Starting HydroGreen-LLM ...
echo URL: http://127.0.0.1:8000
echo Close this window to stop the server.
python run.py --port 8000 --open
if errorlevel 1 (
  echo.
  echo Failed to start. Please run: python run.py
  pause
)
