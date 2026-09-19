#!/bin/bash
# Stop LaunchAgent + any meelmate-print process holding USB.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
AGENT="${HERE}/agent"
BIN="${AGENT}/meelmate-print"
LABEL="com.meelmate.print"
PLIST="${HOME}/Library/LaunchAgents/${LABEL}.plist"

launchctl bootout "gui/$(id -u)/${LABEL}" 2>/dev/null || true
launchctl unload "${PLIST}" 2>/dev/null || true
# Kill by path and by name (covers Terminal / old copies)
pkill -f "${BIN}" 2>/dev/null || true
pkill -f "/meelmate-print" 2>/dev/null || true
pkill -f "python -m meelmate_print" 2>/dev/null || true
sleep 1
exit 0
