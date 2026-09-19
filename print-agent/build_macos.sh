#!/usr/bin/env bash
# Build macOS print agent binary, then pack MeelMate Print.app for cafes.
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

if [[ ! -f "${ROOT}/macos/config.yaml" ]]; then
  echo "Missing macos/config.yaml — copy macos/config.example.yaml and fill token."
  exit 1
fi

# shellcheck disable=SC1091
source "${VENV}/bin/activate"
echo "Using venv: ${VENV} ($(python --version))"
rm -rf build dist/meelmate-print

# Binary only — cafe UI is MeelMate Print.app (see macos/pack_app.sh)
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

chmod +x dist/meelmate-print/meelmate-print

echo ""
echo "Built binary: ${ROOT}/dist/meelmate-print/"
chmod +x "${ROOT}/macos/pack_app.sh"
"${ROOT}/macos/pack_app.sh"
echo "Cafe Macs: send dist/MeelMate-Print-Mac.zip"
