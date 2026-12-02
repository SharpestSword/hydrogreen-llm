@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================
echo   Upload HydroGreen-LLM to GitHub
echo ============================================================
echo.
echo  1. Open: https://github.com/settings/tokens
echo     Generate new token (classic), check [repo] and [workflow]
echo  2. Paste the token below (it will NOT be shown)
echo.
python scripts\upload_github.py --repo hydrogreen-llm
echo.
pause
