@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================
echo  HydroGreen-LLM  public tunnel
echo ============================================================
echo [1/2] starting local server on port 8000 ...
start "HydroGreen Server" cmd /k python run.py --port 8000
timeout /t 3 >nul
echo.
echo [2/2] opening SSH tunnel (localhost.run) ...
echo       Wait for a line like: https://xxxxxxxx.app.lhr.life
echo       Keep THIS window open; closing it kills the public link.
echo.
ssh -T -o StrictHostKeyChecking=no -o UserKnownHostsFile=NUL -o ServerAliveInterval=30 -R 80:127.0.0.1:8000 nokey@localhost.run
echo.
echo Tunnel closed. The public link is no longer available.
pause
