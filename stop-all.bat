@echo off
title FlowCaptchaPT - Stop All
echo ============================================================
echo   Stopping all FlowCaptchaPT instances + Cloudflare Tunnel
echo ============================================================
echo.

:: Kill all uvicorn/python on our ports
for %%p in (8950 19950 19951 8899 8900 8901 8902 8903 8904 8905 8906 8907 8908) do (
    for /f "tokens=5" %%a in ('netstat -ano ^| findstr "LISTENING" ^| findstr ":%%p "') do (
        echo Killing port %%p - PID %%a
        taskkill /PID %%a /T /F >nul 2>&1
    )
)

:: Kill cloudflared
taskkill /IM cloudflared.exe /F >nul 2>&1
echo Killed cloudflared

echo.
echo All processes stopped.
pause
