#!/bin/bash
# Install LaunchAgent for MeelMate Print (called from the .app).
set -euo pipefail
AGENT="$(cd "$(dirname "$0")/agent" && pwd)"
BIN="${AGENT}/meelmate-print"
LABEL="com.meelmate.print"
PLIST="${HOME}/Library/LaunchAgents/${LABEL}.plist"
LOG_DIR="${HOME}/Library/Logs/MeelMate"

mkdir -p "${HOME}/Library/LaunchAgents" "${LOG_DIR}"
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
    <string>--transport</string>
    <string>usb</string>
  </array>
  <key>WorkingDirectory</key>
  <string>${AGENT}</string>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>StandardOutPath</key>
  <string>${LOG_DIR}/print-agent.log</string>
  <key>StandardErrorPath</key>
  <string>${LOG_DIR}/print-agent.err.log</string>
</dict>
</plist>
EOF

launchctl bootstrap "gui/$(id -u)" "${PLIST}" 2>/dev/null || launchctl load "${PLIST}"
