#!/usr/bin/env bash
# Build cafe-facing macOS print agent (no Python required on target Mac).
set -euo pipefail
cd "$(dirname "$0")"

ROOT="$(pwd)"
# Prefer Homebrew Python venv — pyenv builds often lack libpython shared (PyInstaller needs it).
if [[ -x "${ROOT}/.venv-brew/bin/pyinstaller" ]]; then
  VENV="${ROOT}/.venv-brew"
elif [[ -x "${ROOT}/.venv/bin/pyinstaller" ]]; then
  VENV="${ROOT}/.venv"
else
  echo "Create Homebrew venv first:"
  echo "  /opt/homebrew/bin/python3 -m venv .venv-brew"
  echo "  .venv-brew/bin/pip install -r requirements.txt pyinstaller"
  exit 1
fi
LIBUSB_LINK="/opt/homebrew/lib/libusb-1.0.dylib"
LIBUSB="$(/opt/homebrew/bin/python3 -c "import os; print(os.path.realpath('${LIBUSB_LINK}'))" 2>/dev/null || true)"

if [[ ! -f "${LIBUSB}" ]]; then
  echo "libusb missing. brew install libusb"
  exit 1
fi

# shellcheck disable=SC1091
source "${VENV}/bin/activate"
echo "Using venv: ${VENV} ($(python --version))"
rm -rf build dist/meelmate-print

# --noconsole: no black window when LaunchAgent runs; Test Print.command still shows its own messages
pyinstaller \
  --noconfirm \
  --clean \
  --onedir \
  --noconsole \
  --name meelmate-print \
  --paths "${ROOT}" \
  --hidden-import usb.backend.libusb1 \
  --hidden-import serial \
  --add-binary "${LIBUSB}:." \
  "${ROOT}/run_agent.py"

cp config.example.yaml dist/meelmate-print/config.example.yaml
cp START.txt dist/meelmate-print/START.txt
cp SHARE.md dist/meelmate-print/SHARE.md
cp CAFE_INSTALL.md dist/meelmate-print/CAFE_INSTALL.md
# Cafe double-click launchers
cp cafe/"Test Print.command" dist/meelmate-print/
cp cafe/"Install & Start.command" dist/meelmate-print/
cp cafe/"Stop.command" dist/meelmate-print/
cp cafe/"Uninstall.command" dist/meelmate-print/
chmod +x dist/meelmate-print/*.command dist/meelmate-print/meelmate-print

if [[ ! -f dist/meelmate-print/config.yaml ]]; then
  cp config.example.yaml dist/meelmate-print/config.yaml
fi

echo ""
echo "Built: ${ROOT}/dist/meelmate-print/"
echo "Zip that folder for cafe Macs (see CAFE_INSTALL.md)."
echo "Pre-fill config.yaml (token), then cafe:"
echo "  Test Print.command → Install & Start.command"
