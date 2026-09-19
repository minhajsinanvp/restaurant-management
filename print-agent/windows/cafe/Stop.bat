@echo off
REM Cafe: stop background agent + remove auto-start task
setlocal
set "TASK=MeelMatePrint"

schtasks /Delete /TN "%TASK%" /F >nul 2>&1
taskkill /IM meelmate-print.exe /F >nul 2>&1

echo.
echo MeelMate Print stopped.
echo It will not start at login until you run Install ^& Start again.
echo.
pause
