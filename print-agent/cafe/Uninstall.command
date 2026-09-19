#!/bin/bash
# Cafe: remove LaunchAgent so it never auto-starts.
set -euo pipefail
LABEL="com.meelmate.print"
PLIST="${HOME}/Library/LaunchAgents/${LABEL}.plist"

launchctl bootout "gui/$(id -u)/${LABEL}" 2>/dev/null || true
launchctl unload "${PLIST}" 2>/dev/null || true
rm -f "${PLIST}"
pkill -f "/meelmate-print" 2>/dev/null || true

echo ""
echo "MeelMate Print uninstalled (auto-start removed)."
echo "You can delete the MeelMate Print folder if you want."
echo ""
read -r -p "Press Enter to close…"
