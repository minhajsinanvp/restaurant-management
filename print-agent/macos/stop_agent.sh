#!/bin/bash
# Stop LaunchAgent for MeelMate Print.
set -euo pipefail
AGENT="$(cd "$(dirname "$0")/agent" && pwd)"
BIN="${AGENT}/meelmate-print"
LABEL="com.meelmate.print"
PLIST="${HOME}/Library/LaunchAgents/${LABEL}.plist"

launchctl bootout "gui/$(id -u)/${LABEL}" 2>/dev/null || true
launchctl unload "${PLIST}" 2>/dev/null || true
pkill -f "${BIN}" 2>/dev/null || true
exit 0
