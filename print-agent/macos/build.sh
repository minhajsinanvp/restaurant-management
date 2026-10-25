#!/usr/bin/env bash
# Build MeelMate Print.app (menu-bar app + Printers window) → dist/MeelMate-Print-<v>.dmg + .zip
#
#   ./build.sh                 generic app: the café connects it in the app (token pasted once)
#   ./build.sh --bake-config   also bakes ./config.yaml (with its token) in, for ONE shop only
#
# See docs/v2/types/print-agent.md § Mac app.
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(pwd)"
CORE="$(cd "${ROOT}/../core" && pwd)"  # shared agent code + tests (Mac and Windows)

BAKE=0
for arg in "$@"; do
  case "$arg" in
    --bake-config) BAKE=1 ;;
    *) echo "Unknown option: $arg (use --bake-config)"; exit 1 ;;
  esac
done

if [[ -x "${ROOT}/.venv-brew/bin/pyinstaller" ]]; then
  VENV="${ROOT}/.venv-brew"
elif [[ -x "${ROOT}/.venv/bin/pyinstaller" ]]; then
  VENV="${ROOT}/.venv"
else
  echo "Create venv first (Python >= 3.10 for Bluetooth):"
  echo "  /opt/homebrew/bin/python3 -m venv .venv-brew"
  echo "  .venv-brew/bin/pip install -r ../core/requirements.txt pyinstaller"
  exit 1
fi
PY="${VENV}/bin/python"

LIBUSB_LINK="/opt/homebrew/lib/libusb-1.0.dylib"
LIBUSB="$("${PY}" -c "import os; print(os.path.realpath('${LIBUSB_LINK}'))" 2>/dev/null || true)"
if [[ ! -f "${LIBUSB}" ]]; then
  echo "libusb missing (USB printers). brew install libusb"
  exit 1
fi
if [[ "${BAKE}" == 1 && ! -f "${ROOT}/config.yaml" ]]; then
  echo "--bake-config needs config.yaml (copy config.example.yaml, fill token)."
  exit 1
fi

VERSION="$(cd "${CORE}" && "${PY}" -c "from meelmate_print.config import AGENT_VERSION; print(AGENT_VERSION)")"
NAME="MeelMate Print"
echo "Building ${NAME} ${VERSION} with $("${PY}" --version)"

echo "Running tests…"
( cd "${CORE}" && "${PY}" -m unittest discover -s tests >/dev/null 2>&1 ) \
  || { ( cd "${CORE}" && "${PY}" -m unittest discover -s tests ); exit 1; }

WORK="${ROOT}/build/app"
rm -rf "${WORK}" "dist/${NAME}.app" "dist/${NAME}"
mkdir -p "${WORK}"

# --- icon ---
ICON_ARGS=()
PNG="${ROOT}/../../brand/meelmate-logo.png"
if [[ -f "${PNG}" ]]; then
  ICONSET="${WORK}/AppIcon.iconset"
  mkdir -p "${ICONSET}"
  for size in 16 32 128 256 512; do
    sips -z "${size}" "${size}" "${PNG}" --out "${ICONSET}/icon_${size}x${size}.png" >/dev/null
    double=$((size * 2))
    sips -z "${double}" "${double}" "${PNG}" --out "${ICONSET}/icon_${size}x${size}@2x.png" >/dev/null
  done
  if iconutil -c icns "${ICONSET}" -o "${WORK}/AppIcon.icns" 2>/dev/null; then
    ICON_ARGS=(--icon "${WORK}/AppIcon.icns")
  fi
fi

DATA_ARGS=()
if [[ "${BAKE}" == 1 ]]; then
  DATA_ARGS=(--add-data "${ROOT}/config.yaml:.")
  echo "Baking config.yaml into the app — this build is for ONE shop, never share it."
fi

"${VENV}/bin/pyinstaller" \
  --noconfirm \
  --clean \
  --windowed \
  --onedir \
  --name "${NAME}" \
  --osx-bundle-identifier com.meelmate.print \
  --workpath "${WORK}/pyi" \
  --specpath "${WORK}" \
  --distpath "${ROOT}/dist" \
  --paths "${CORE}" \
  --collect-submodules meelmate_print \
  --add-data "${CORE}/meelmate_print/ui:meelmate_print/ui" \
  --hidden-import usb.backend.libusb1 \
  --hidden-import serial \
  --hidden-import IOBluetooth \
  --hidden-import AppKit \
  --hidden-import Foundation \
  --hidden-import PyObjCTools.AppHelper \
  --hidden-import WebKit \
  --add-binary "${LIBUSB}:." \
  "${ICON_ARGS[@]+"${ICON_ARGS[@]}"}" \
  "${DATA_ARGS[@]+"${DATA_ARGS[@]}"}" \
  "${ROOT}/run_app.py"

APP="${ROOT}/dist/${NAME}.app"
PLIST="${APP}/Contents/Info.plist"
pb() { /usr/libexec/PlistBuddy -c "$1" "${PLIST}" >/dev/null 2>&1 || true; }
set_key() { # set_key Key type value
  pb "Delete :$1"
  /usr/libexec/PlistBuddy -c "Add :$1 $2 $3" "${PLIST}"
}
set_key CFBundleDisplayName string "${NAME}"
set_key CFBundleShortVersionString string "${VERSION}"
set_key CFBundleVersion string "${VERSION}"
set_key LSUIElement bool true               # menu-bar app: no Dock icon
set_key LSMinimumSystemVersion string 11.0  # SF Symbols in the menu bar
set_key NSBluetoothAlwaysUsageDescription string \
  "MeelMate Print sends kitchen tickets (KOTs) and bills to your Bluetooth receipt printer."
set_key NSHumanReadableCopyright string "MeelMate"

# Info.plist changed → sign again (ad-hoc; notarisation needs an Apple developer account).
codesign --force --deep --sign - "${APP}"
codesign --verify --deep --strict "${APP}"
xattr -cr "${APP}" 2>/dev/null || true

# Smoke test the bundled CLI (same binary the app runs as its agent) and the Printers window page.
"${APP}/Contents/MacOS/${NAME}" --preview "${CORE}/tests/fixtures/kot_bar.json" >/dev/null
find "${APP}" -path "*meelmate_print/ui/printers.html" | grep -q . || { echo "printers.html missing from the app"; exit 1; }
echo "Bundled agent preview + Printers window page OK"

# --- zip + dmg ---
SUFFIX=""
[[ "${BAKE}" == 1 ]] && SUFFIX="-shop"
ZIP="${ROOT}/dist/MeelMate-Print-${VERSION}${SUFFIX}.zip"
DMG="${ROOT}/dist/MeelMate-Print-${VERSION}${SUFFIX}.dmg"
rm -f "${ZIP}" "${DMG}"
( cd "${ROOT}/dist" && ditto -c -k --sequesterRsrc --keepParent "${NAME}.app" "$(basename "${ZIP}")" )

STAGE="${WORK}/dmg"
rm -rf "${STAGE}"
mkdir -p "${STAGE}"
ditto "${APP}" "${STAGE}/${NAME}.app"
ln -s /Applications "${STAGE}/Applications"
hdiutil create -quiet -volname "${NAME}" -srcfolder "${STAGE}" -ov -format UDZO "${DMG}"

echo ""
echo "Done:"
echo "  ${DMG}   (café: open, drag to Applications, open, Connect to MeelMate)"
echo "  ${ZIP}"
