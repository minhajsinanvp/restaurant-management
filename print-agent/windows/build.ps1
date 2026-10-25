# Build Windows print agent (onedir). Run on Windows. The agent code is the shared
# ..\core\meelmate_print package (same as the Mac app, 0.10.0) - nothing to copy.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$Core = (Resolve-Path "..\core").Path

if (-not (Test-Path ".venv\Scripts\pyinstaller.exe")) {
  Write-Host "Create venv first:"
  Write-Host "  py -3 -m venv .venv"
  Write-Host "  .\.venv\Scripts\pip install -r requirements.txt pyinstaller"
  exit 1
}

Write-Host "Running tests..."
Push-Location $Core
& "$PSScriptRoot\.venv\Scripts\python.exe" -m unittest discover -s tests
if ($LASTEXITCODE -ne 0) { Pop-Location; exit 1 }
Pop-Location

& .\.venv\Scripts\Activate.ps1
Write-Host "Building meelmate-print (Windows onedir, noconsole)..."
Remove-Item -Recurse -Force build, dist\meelmate-print -ErrorAction SilentlyContinue

& pyinstaller `
  --noconfirm `
  --clean `
  --onedir `
  --noconsole `
  --name meelmate-print `
  --paths $Core `
  --hidden-import usb.backend.libusb1 `
  --hidden-import serial `
  --collect-data tzdata `
  "$Core\run_agent.py"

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
