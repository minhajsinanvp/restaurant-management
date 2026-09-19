@echo off
REM Cafe: same as Stop — remove auto-start (Windows has no separate plist)
setlocal
set "TASK=MeelMatePrint"

schtasks /Delete /TN "%TASK%" /F >nul 2>&1
taskkill /IM meelmate-print.exe /F >nul 2>&1

echo.
echo MeelMate Print uninstalled (auto-start removed).
echo You can delete the MeelMate Print folder if you want.
echo.
pause
