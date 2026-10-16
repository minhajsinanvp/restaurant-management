#!/usr/bin/env bash
# Build meelmate-print binary + MeelMate Print.app zip.
# Edit config.yaml first (api_base, tenant_slug, token).
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(pwd)"

if [[ -x "${ROOT}/.venv-brew/bin/pyinstaller" ]]; then
  VENV="${ROOT}/.venv-brew"
elif [[ -x "${ROOT}/.venv/bin/pyinstaller" ]]; then
  VENV="${ROOT}/.venv"
else
  echo "Create venv first:"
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
if [[ ! -f "${ROOT}/config.yaml" ]]; then
  echo "Missing config.yaml — copy config.example.yaml and fill token."
  exit 1
fi

# shellcheck disable=SC1091
source "${VENV}/bin/activate"
echo "Using venv: ${VENV} ($(python --version))"
rm -rf build dist/meelmate-print

"${VENV}/bin/pyinstaller" \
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

# --- pack .app ---
SRC="${ROOT}/dist/meelmate-print"
APP="${ROOT}/dist/MeelMate Print.app"
TMP_APP="${ROOT}/dist/_pack_stub.app"
CFG="${ROOT}/config.yaml"

rm -rf "${APP}" "${TMP_APP}"
osacompile -o "${TMP_APP}" "${ROOT}/MeelMatePrint.applescript"
mv "${TMP_APP}" "${APP}"

/usr/libexec/PlistBuddy -c "Set :CFBundleName MeelMate Print" "${APP}/Contents/Info.plist" 2>/dev/null || true
/usr/libexec/PlistBuddy -c "Set :CFBundleDisplayName MeelMate Print" "${APP}/Contents/Info.plist" 2>/dev/null || true
/usr/libexec/PlistBuddy -c "Set :CFBundleIdentifier com.meelmate.print.app" "${APP}/Contents/Info.plist" 2>/dev/null || true
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString 0.4.0" "${APP}/Contents/Info.plist" 2>/dev/null || true
/usr/libexec/PlistBuddy -c "Set :CFBundleVersion 0.4.0" "${APP}/Contents/Info.plist" 2>/dev/null || true

AGENT="${APP}/Contents/Resources/agent"
mkdir -p "${AGENT}/_internal"
cp "${SRC}/meelmate-print" "${AGENT}/meelmate-print"
chmod +x "${AGENT}/meelmate-print"
rsync -a --delete "${SRC}/_internal/" "${AGENT}/_internal/"
cp "${CFG}" "${AGENT}/config.yaml"

PNG="${ROOT}/../../brand/meelmate-logo.png"
if [[ -f "${PNG}" ]] && command -v sips >/dev/null; then
  ICONSET="$(mktemp -d)/App.iconset"
  mkdir -p "${ICONSET}"
  sips -z 512 512 "${PNG}" --out "${ICONSET}/icon_256x256.png" >/dev/null
  sips -z 512 512 "${PNG}" --out "${ICONSET}/icon_512x512.png" >/dev/null
  iconutil -c icns "${ICONSET}" -o "${APP}/Contents/Resources/AppIcon.icns" 2>/dev/null || true
  /usr/libexec/PlistBuddy -c 'Add :CFBundleIconFile string AppIcon' "${APP}/Contents/Info.plist" 2>/dev/null || true
fi

codesign --force --deep -s - "${APP}" 2>/dev/null || true
xattr -cr "${APP}" 2>/dev/null || true

ZIP="${ROOT}/dist/MeelMate-Print-Mac.zip"
rm -f "${ZIP}"
( cd "${ROOT}/dist" && ditto -c -k --sequesterRsrc --keepParent "MeelMate Print.app" "MeelMate-Print-Mac.zip" )

echo ""
echo "Done: ${ZIP}"
echo "Edit config.yaml → ./build.sh → send zip to cafe."
