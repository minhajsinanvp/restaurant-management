@echo off
REM Cafe: install Task Scheduler job — background + start at every logon
setlocal EnableDelayedExpansion
cd /d "%~dp0"
set "DIR=%CD%"
set "EXE=%DIR%\meelmate-print.exe"
set "TASK=MeelMatePrint"
set "XML=%TEMP%\MeelMatePrint.xml"

if not exist "%EXE%" (
  echo ERROR: meelmate-print.exe not found next to this script.
  echo Keep the whole MeelMate Print folder together.
  pause
  exit /b 1
)

if not exist "%DIR%\config.yaml" (
  echo ERROR: config.yaml missing. Ask MeelMate to send a configured zip,
  echo or copy config.example.yaml to config.yaml and fill token.
  pause
  exit /b 1
)

schtasks /Delete /TN "%TASK%" /F >nul 2>&1

REM Escape path for XML (& -> &amp; etc. rarely needed in cafe paths)
(
echo ^<?xml version="1.0" encoding="UTF-16"?^>
echo ^<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task"^>
echo   ^<Triggers^>
echo     ^<LogonTrigger^>
echo       ^<Enabled^>true^</Enabled^>
echo     ^</LogonTrigger^>
echo   ^</Triggers^>
echo   ^<Principals^>
echo     ^<Principal id="Author"^>
echo       ^<LogonType^>InteractiveToken^</LogonType^>
echo       ^<RunLevel^>LeastPrivilege^</RunLevel^>
echo     ^</Principal^>
echo   ^</Principals^>
echo   ^<Settings^>
echo     ^<MultipleInstancesPolicy^>IgnoreNew^</MultipleInstancesPolicy^>
echo     ^<DisallowStartIfOnBatteries^>false^</DisallowStartIfOnBatteries^>
echo     ^<StopIfGoingOnBatteries^>false^</StopIfGoingOnBatteries^>
echo     ^<AllowHardTerminate^>true^</AllowHardTerminate^>
echo     ^<StartWhenAvailable^>true^</StartWhenAvailable^>
echo     ^<RunOnlyIfNetworkAvailable^>false^</RunOnlyIfNetworkAvailable^>
echo     ^<AllowStartOnDemand^>true^</AllowStartOnDemand^>
echo     ^<Enabled^>true^</Enabled^>
echo     ^<Hidden^>true^</Hidden^>
echo     ^<ExecutionTimeLimit^>PT0S^</ExecutionTimeLimit^>
echo     ^<RestartOnFailure^>
echo       ^<Interval^>PT1M^</Interval^>
echo       ^<Count^>3^</Count^>
echo     ^</RestartOnFailure^>
echo   ^</Settings^>
echo   ^<Actions Context="Author"^>
echo     ^<Exec^>
echo       ^<Command^>%EXE%^</Command^>
echo       ^<WorkingDirectory^>%DIR%^</WorkingDirectory^>
echo     ^</Exec^>
echo   ^</Actions^>
echo ^</Task^>
) > "%XML%"

schtasks /Create /TN "%TASK%" /XML "%XML%" /F
if errorlevel 1 (
  echo XML task failed — trying simple ONLOGON...
  schtasks /Create /TN "%TASK%" /SC ONLOGON /RL LIMITED /TR "\"%EXE%\"" /F
  if errorlevel 1 (
    echo ERROR: could not create scheduled task.
    pause
    exit /b 1
  )
)

del "%XML%" >nul 2>&1

powershell -NoProfile -WindowStyle Hidden -Command ^
  "Start-Process -FilePath '%EXE%' -WorkingDirectory '%DIR%' -WindowStyle Hidden"

echo.
echo MeelMate Print is installed and running in the background.
echo It will start again after you restart or shut down this PC.
echo.
echo Do NOT move this folder after install:
echo   %DIR%
echo.
echo To stop: open Stop.bat
echo.
pause
