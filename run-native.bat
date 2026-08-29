@echo off
setlocal
title TaskAutomator Native Client
if not exist "%~dp0dist\TaskAutomatorNativePortable.exe" (
    echo ERROR: Native client not found in dist\TaskAutomatorNativePortable.exe
    pause
    exit /b 1
)
set "TASKAUTOMATOR_PORT=8770"
powershell -NoProfile -Command "$listener = Get-NetTCPConnection -LocalPort 8770 -State Listen -ErrorAction SilentlyContinue; if ($listener) { exit 0 } else { exit 1 }"
if not errorlevel 1 (
    set "TASKAUTOMATOR_PORT=8771"
    echo Port 8770 is already in use. Starting on port 8771.
)
cd /d "%~dp0dist"
TaskAutomatorNativePortable.exe --port %TASKAUTOMATOR_PORT%
pause
