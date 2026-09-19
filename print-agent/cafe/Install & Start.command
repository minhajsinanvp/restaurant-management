#!/bin/bash
# Cafe: install LaunchAgent — runs in background and starts at every login.
set -euo pipefail
cd "$(dirname "$0")"
DIR="$(pwd)"
BIN="${DIR}/meelmate-print"
LABEL="com.meelmate.print"
PLIST="${HOME}/Library/LaunchAgents/${LABEL}.plist"
LOG_DIR="${HOME}/Library/Logs/MeelMate"
LOG_OUT="${LOG_DIR}/print-agent.log"
LOG_ERR="${LOG_DIR}/print-agent.err.log"

if [[ ! -x "${BIN}" ]]; then
  echo "ERROR: meelmate-print not found next to this script."
  echo "Keep the whole MeelMate Print folder together."
  read -r -p "Press Enter to close…"
  exit 1
fi

if [[ ! -f "${DIR}/config.yaml" ]]; then
  echo "ERROR: config.yaml missing. Ask MeelMate to send a configured zip,"
  echo "or copy config.example.yaml → config.yaml and fill token."
  read -r -p "Press Enter to close…"
  exit 1
fi

mkdir -p "${HOME}/Library/LaunchAgents" "${LOG_DIR}"

# Stop previous instance if any
launchctl bootout "gui/$(id -u)/${LABEL}" 2>/dev/null || true
launchctl unload "${PLIST}" 2>/dev/null || true

cat > "${PLIST}" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>${LABEL}</string>
  <key>ProgramArguments</key>
  <array>
    <string>${BIN}</string>
  </array>
  <key>WorkingDirectory</key>
  <string>${DIR}</string>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>StandardOutPath</key>
  <string>${LOG_OUT}</string>
  <key>StandardErrorPath</key>
  <string>${LOG_ERR}</string>
</dict>
</plist>
EOF

launchctl bootstrap "gui/$(id -u)" "${PLIST}" 2>/dev/null || launchctl load "${PLIST}"

echo ""
echo "MeelMate Print is installed and running in the background."
echo "It will start again after you restart or shut down this Mac."
echo ""
echo "Do NOT move this folder after install:"
echo "  ${DIR}"
echo ""
echo "Logs: ${LOG_OUT}"
echo "To stop: open Stop.command"
echo ""
read -r -p "Press Enter to close…"
