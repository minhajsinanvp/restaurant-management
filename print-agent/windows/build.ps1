# Build MeelMate Print for Windows: tests -> MeelMatePrint.exe (PyInstaller onedir, windowed)
# -> MeelMate-Print-Setup-<version>.exe (Inno Setup). Runs on a Windows PC or on GitHub Actions
# (.github/workflows/print-app-windows.yml). The agent code is the shared ..\core package.
#
#   .\build.ps1          local: makes .venv (Python 3.12 64-bit) the first time
#   .\build.ps1 -Ci      GitHub Actions: uses the runner's Python
#
# See docs/v2/types/print-agent.md § Windows app.
param([switch]$Ci)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$Core = (Resolve-Path "..\core").Path
$Brand = Join-Path $PSScriptRoot "..\..\brand\meelmate-logo.png"

function Step($name) { Write-Host ""; Write-Host "== $name" -ForegroundColor Cyan }
function Check($what) { if ($LASTEXITCODE -ne 0) { throw "$what failed (exit $LASTEXITCODE)" } }

if ($Ci) {
  $Py = "python"
} else {
  if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Step "Creating .venv"
    py -3.12 -m venv .venv; Check "venv"
  }
  $Py = (Resolve-Path ".venv\Scripts\python.exe").Path
}

Step "Installing packages"
& $Py -m pip install --upgrade pip --quiet; Check "pip upgrade"
& $Py -m pip install -r requirements.txt pyinstaller --quiet; Check "pip install"

Step "Running tests (shared core)"
Push-Location $Core
& $Py -m unittest discover -s tests; $code = $LASTEXITCODE
Pop-Location
if ($code -ne 0) { throw "tests failed" }

$Version = (& $Py -c "import sys; sys.path.insert(0, r'$Core'); from meelmate_print.config import AGENT_VERSION; print(AGENT_VERSION)").Trim()
Check "version"
Write-Host "MeelMate Print $Version"

Step "Icon"
$Icon = Join-Path $PSScriptRoot "build\app.ico"  # absolute: PyInstaller reads paths from build\
& $Py make_icon.py $Brand $Icon; Check "icon"

Step "PyInstaller"
Remove-Item -Recurse -Force build\pyi, dist -ErrorAction SilentlyContinue
& $Py -m PyInstaller `
  --noconfirm --clean --onedir --windowed `
  --name MeelMatePrint `
  --icon $Icon `
  --workpath build\pyi --specpath build `
  --paths $Core `
  --add-data "$Core\meelmate_print\ui;meelmate_print\ui" `
  --collect-submodules meelmate_print `
  --collect-all webview `
  --collect-all clr_loader `
  --hidden-import clr `
  --hidden-import pystray._win32 `
  --hidden-import win32print `
  --hidden-import win32timezone `
  --hidden-import serial.tools.list_ports `
  --collect-data tzdata `
  run_app.py
Check "PyInstaller"

$Exe = "dist\MeelMatePrint\MeelMatePrint.exe"
if (-not (Test-Path "dist\MeelMatePrint\_internal\meelmate_print\ui\printers.html")) {
  throw "printers.html is missing from the build"
}

Step "Smoke test (bundled CLI)"
$fixture = Join-Path $Core "tests\fixtures\kot_bar.json"
$p = Start-Process -FilePath $Exe -ArgumentList @("--preview", "`"$fixture`"", "--width", "58") `
  -RedirectStandardOutput "build\smoke.txt" -RedirectStandardError "build\smoke-err.txt" -Wait -PassThru
if ($p.ExitCode -ne 0) { Get-Content build\smoke-err.txt; throw "bundled preview failed (exit $($p.ExitCode))" }
if (-not (Select-String -Path build\smoke.txt -Pattern "Kot No" -Quiet)) { Get-Content build\smoke.txt; throw "bundled preview printed nothing" }
Write-Host "bundled preview OK"

Step "Installer (Inno Setup)"
$Iscc = (Get-Command iscc.exe -ErrorAction SilentlyContinue).Source
if (-not $Iscc) { $Iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" }
if (-not (Test-Path $Iscc)) {
  if ($Ci) { choco install innosetup -y --no-progress; $Iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" }
  else { throw "Inno Setup 6 not found: install it from jrsoftware.org (or choco install innosetup)" }
}
& $Iscc "/DAppVersion=$Version" installer.iss; Check "Inno Setup"

Write-Host ""
Write-Host "Done:" -ForegroundColor Green
Get-ChildItem dist\MeelMate-Print-Setup-*.exe | ForEach-Object { Write-Host "  $($_.FullName)" }
