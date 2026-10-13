# Build Windows print agent (onedir). Run on Windows after copying source from macos/.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path "meelmate_print")) {
  Write-Host "Copy source first:"
  Write-Host "  Copy-Item -Recurse ..\macos\meelmate_print .\meelmate_print"
  Write-Host "  Copy-Item ..\macos\run_agent.py .\run_agent.py"
  exit 1
}
if (-not (Test-Path "run_agent.py")) {
  Write-Host "Missing run_agent.py — copy from ..\macos\run_agent.py"
  exit 1
}
if (-not (Test-Path ".venv\Scripts\pyinstaller.exe")) {
  Write-Host "Create venv first:"
  Write-Host "  py -3 -m venv .venv"
  Write-Host "  .\.venv\Scripts\pip install -r requirements.txt pyinstaller"
  exit 1
}

& .\.venv\Scripts\Activate.ps1
Write-Host "Building meelmate-print (Windows onedir, noconsole)..."
Remove-Item -Recurse -Force build, dist\meelmate-print -ErrorAction SilentlyContinue

& pyinstaller `
  --noconfirm `
  --clean `
  --onedir `
  --noconsole `
  --name meelmate-print `
  --paths . `
  --hidden-import usb.backend.libusb1 `
  --hidden-import serial `
  --collect-data tzdata `
  .\run_agent.py

Copy-Item config.example.yaml dist\meelmate-print\config.example.yaml
Copy-Item "cafe\Test Print.bat" dist\meelmate-print\
Copy-Item "cafe\Install & Start.bat" dist\meelmate-print\
Copy-Item "cafe\Stop.bat" dist\meelmate-print\
Copy-Item "cafe\Uninstall.bat" dist\meelmate-print\
if (-not (Test-Path dist\meelmate-print\config.yaml)) {
  Copy-Item config.example.yaml dist\meelmate-print\config.yaml
}

Write-Host ""
Write-Host "Built: dist\meelmate-print\"
Write-Host "Pre-fill config.yaml (token), then zip the folder for cafes."
