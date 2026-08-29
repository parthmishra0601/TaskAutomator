@echo off
setlocal
title TaskAutomator Cloudflare Tunnel
set "ORIGIN_PORT=8770"
set "LOG_FILE=%~dp0cloudflare-tunnel.log"

powershell -NoProfile -Command "$origin = Get-NetTCPConnection -LocalPort %ORIGIN_PORT% -State Listen -ErrorAction SilentlyContinue; if (-not $origin) { exit 1 }"
if errorlevel 1 (
    echo ERROR: TaskAutomator is not running on port %ORIGIN_PORT%.
    echo Start the browser server first, then run this file again.
    pause
    exit /b 1
)

powershell -NoProfile -Command "$running = Get-CimInstance Win32_Process -Filter 'Name = ''cloudflared.exe''' | Where-Object { $_.CommandLine -match '127\.0\.0\.1:%ORIGIN_PORT%' }; if ($running) { exit 0 } else { exit 1 }"
if not errorlevel 1 (
    echo Cloudflare Tunnel is already running.
    echo Check cloudflare-tunnel.log for the current URL.
    pause
    exit /b 0
)

powershell -NoProfile -Command "Start-Process -FilePath 'C:\Program Files (x86)\cloudflared\cloudflared.exe' -ArgumentList 'tunnel --url http://127.0.0.1:%ORIGIN_PORT% --logfile %LOG_FILE%' -WindowStyle Hidden"
if errorlevel 1 (
    echo ERROR: Could not start Cloudflare Tunnel.
    pause
    exit /b 1
)

echo Cloudflare Tunnel started in the background.
echo The public URL is written to:
echo %LOG_FILE%
echo Keep the laptop and TaskAutomator server running.
pause
