@echo off
rem Double-click to stop Kural.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" -Down
echo.
pause
