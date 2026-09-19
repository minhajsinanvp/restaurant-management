# Build cafe-facing Windows print agent (onedir — zip & share the folder).
# Run in PowerShell on Windows with Python 3.11+ and libusb available.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".venv\Scripts\pyinstaller.exe")) {
  Write-Host "Create venv first:"
  Write-Host "  py -3 -m venv .venv"
  Write-Host "  .\.venv\Scripts\pip install -r requirements.txt pyinstaller"
  exit 1
}

& .\.venv\Scripts\Activate.ps1
Write-Host "Building meelmate-print (Windows onedir)..."
Remove-Item -Recurse -Force build, dist\meelmate-print -ErrorAction SilentlyContinue

& pyinstaller `
  --noconfirm `
  --clean `
  --onedir `
  --name meelmate-print `
  --paths . `
  --hidden-import usb.backend.libusb1 `
  --hidden-import serial `
  .\run_agent.py

Copy-Item config.example.yaml dist\meelmate-print\config.example.yaml
Copy-Item START.txt dist\meelmate-print\START.txt
Copy-Item SHARE.md dist\meelmate-print\SHARE.md
if (-not (Test-Path dist\meelmate-print\config.yaml)) {
  Copy-Item config.example.yaml dist\meelmate-print\config.yaml
}

Write-Host ""
Write-Host "Built: dist\meelmate-print\"
Write-Host "Zip that folder for Windows cafes. Edit config.yaml on each PC."
Write-Host "  .\dist\meelmate-print\meelmate-print.exe --test-page"
Write-Host "Note: Food Chow USB may need Zadig WinUSB driver once."
