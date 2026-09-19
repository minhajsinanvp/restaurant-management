#!/usr/bin/env bash
# Pack dist/meelmate-print binary into MeelMate Print.app (macOS cafe ship).
# Uses only: binary + _internal + macos/config.yaml + install/stop scripts.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
MACOS="${ROOT}/macos"
SRC="${ROOT}/dist/meelmate-print"
APP="${ROOT}/dist/MeelMate Print.app"
TMP_APP="${ROOT}/dist/_pack_stub.app"
CFG="${MACOS}/config.yaml"

if [[ ! -x "${SRC}/meelmate-print" ]]; then
  echo "Build the binary first: ./build_macos.sh"
  exit 1
fi

if [[ ! -f "${CFG}" ]]; then
  echo "Missing ${CFG}"
  echo "Copy macos/config.example.yaml → macos/config.yaml and fill token."
  exit 1
fi

rm -rf "${APP}" "${TMP_APP}"
osacompile -o "${TMP_APP}" "${MACOS}/MeelMatePrint.applescript"
mv "${TMP_APP}" "${APP}"

/usr/libexec/PlistBuddy -c "Set :CFBundleName MeelMate Print" "${APP}/Contents/Info.plist" 2>/dev/null || true
/usr/libexec/PlistBuddy -c "Set :CFBundleDisplayName MeelMate Print" "${APP}/Contents/Info.plist" 2>/dev/null || true
/usr/libexec/PlistBuddy -c "Set :CFBundleIdentifier com.meelmate.print.app" "${APP}/Contents/Info.plist" 2>/dev/null || true
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString 0.2.0" "${APP}/Contents/Info.plist" 2>/dev/null || true
/usr/libexec/PlistBuddy -c "Set :CFBundleVersion 0.2.0" "${APP}/Contents/Info.plist" 2>/dev/null || true

AGENT="${APP}/Contents/Resources/agent"
mkdir -p "${AGENT}/_internal"
cp "${SRC}/meelmate-print" "${AGENT}/meelmate-print"
chmod +x "${AGENT}/meelmate-print"
rsync -a --delete "${SRC}/_internal/" "${AGENT}/_internal/"
cp "${CFG}" "${AGENT}/config.yaml"

cp "${MACOS}/install_agent.sh" "${APP}/Contents/Resources/install_agent.sh"
cp "${MACOS}/stop_agent.sh" "${APP}/Contents/Resources/stop_agent.sh"
chmod +x "${APP}/Contents/Resources/install_agent.sh" "${APP}/Contents/Resources/stop_agent.sh"

PNG="${ROOT}/../brand/meelmate-logo.png"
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
(
  cd "${ROOT}/dist"
  ditto -c -k --sequesterRsrc --keepParent "MeelMate Print.app" "MeelMate-Print-Mac.zip"
)

echo ""
echo "Customer file: ${ZIP}"
echo "Config from: ${CFG}"
echo "First open: right-click MeelMate Print → Open."
