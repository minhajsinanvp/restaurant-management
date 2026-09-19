@echo off
REM Cafe: one-shot USB test page
cd /d "%~dp0"
echo MeelMate Print — Test Print
echo Plug USB printer, power ON, paper correct side.
echo.
meelmate-print.exe --transport usb --test-page
echo.
echo Look at the paper for USB TEST OK / MEELMATE.
echo If blank: flip the paper roll, then try again.
echo.
pause
