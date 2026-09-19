#!/bin/bash
# Cafe: stop background print agent (Unload LaunchAgent).
set -euo pipefail
LABEL="com.meelmate.print"
PLIST="${HOME}/Library/LaunchAgents/${LABEL}.plist"

launchctl bootout "gui/$(id -u)/${LABEL}" 2>/dev/null || true
launchctl unload "${PLIST}" 2>/dev/null || true

# Best-effort kill if still running
pkill -f "/meelmate-print" 2>/dev/null || true

echo ""
echo "MeelMate Print stopped."
echo "It will not start at login until you run Install & Start again."
echo "(Or delete ${PLIST})"
echo ""
read -r -p "Press Enter to close…"
