#!/usr/bin/env bash
# Build cafe-facing Linux print agent (onedir — zip & share the folder).
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(pwd)"

if [[ -x "${ROOT}/.venv/bin/pyinstaller" ]]; then
  VENV="${ROOT}/.venv"
else
  echo "Create venv first:"
  echo "  python3 -m venv .venv"
  echo "  .venv/bin/pip install -r requirements.txt pyinstaller"
  exit 1
fi

# shellcheck disable=SC1091
source "${VENV}/bin/activate"
echo "Using venv: ${VENV} ($(python --version))"
rm -rf build dist/meelmate-print

LIBUSB_ARGS=()
for candidate in /usr/lib/x86_64-linux-gnu/libusb-1.0.so* /usr/lib/libusb-1.0.so*; do
  if [[ -f "${candidate}" ]]; then
    LIBUSB_ARGS+=(--add-binary "${candidate}:.")
    break
  fi
done

pyinstaller \
  --noconfirm \
  --clean \
  --onedir \
  --name meelmate-print \
  --paths "${ROOT}" \
  --hidden-import usb.backend.libusb1 \
  --hidden-import serial \
  "${LIBUSB_ARGS[@]}" \
  "${ROOT}/run_agent.py"

cp config.example.yaml dist/meelmate-print/config.example.yaml
cp START.txt dist/meelmate-print/START.txt
cp SHARE.md dist/meelmate-print/SHARE.md
cp CAFE_INSTALL.md dist/meelmate-print/CAFE_INSTALL.md
if [[ ! -f dist/meelmate-print/config.yaml ]]; then
  cp config.example.yaml dist/meelmate-print/config.yaml
fi

echo ""
echo "Built: ${ROOT}/dist/meelmate-print/"
echo "Zip that folder for Linux cafes. Edit config.yaml on each PC."
echo "  ./dist/meelmate-print/meelmate-print --test-page"
