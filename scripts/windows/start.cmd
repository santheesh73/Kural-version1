@echo off
rem Double-click to set up and start Kural (needs Docker Desktop running).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" %*
echo.
pause
