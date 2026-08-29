@echo off
title TaskAutomator - System Watchdog ^& Performance Optimizer
echo ========================================================
echo Starting TaskAutomator System Watchdog ^& Control Center...
echo ========================================================
if not defined TASKAUTOMATOR_PASSWORD (
	set /p TASKAUTOMATOR_PASSWORD=Enter TaskAutomator password: 
)
if not defined TASKAUTOMATOR_PASSWORD (
	echo ERROR: A password is required. The server was not started.
	pause
	exit /b 1
)
set "TASKAUTOMATOR_PORT=8765"
powershell -NoProfile -Command "$listener = Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue; if ($listener) { exit 0 } else { exit 1 }"
if not errorlevel 1 (
	set "TASKAUTOMATOR_PORT=8766"
	echo Port 8765 is already in use. Starting on port 8766.
)
python main.py --port %TASKAUTOMATOR_PORT%
pause
