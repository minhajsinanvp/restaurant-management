#!/usr/bin/env bash
# Run a MeelMate restart on the droplet from your laptop.
#
# Usage:
#   ./meelmate-restart-remote.sh api
#   ./meelmate-restart-remote.sh docker
#   ./meelmate-restart-remote.sh full
#   ./meelmate-restart-remote.sh deploy
#
# SSH host (override): MEELMATE_SSH=meelmate

set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
HOST="${MEELMATE_SSH:-meelmate}"
MODE="${1:-}"

if [[ -z "${MODE}" || "${MODE}" == "-h" || "${MODE}" == "--help" ]]; then
  echo "Usage: $0 api|backend|docker|frontends|caddy|full|deploy"
  echo "SSH: ${HOST} (set MEELMATE_SSH to override)"
  exit 1
fi

echo "==> ssh ${HOST} → meelmate-restart.sh ${MODE}"
# Prefer script already on server; else pipe local script
if ssh -o BatchMode=yes "${HOST}" "test -x /home/meelmate/code/scripts/meelmate-restart.sh" 2>/dev/null; then
  ssh "${HOST}" "bash /home/meelmate/code/scripts/meelmate-restart.sh ${MODE}"
elif ssh -o BatchMode=yes "${HOST}" "test -x /opt/meelmate/scripts/meelmate-restart.sh" 2>/dev/null; then
  ssh "${HOST}" "bash /opt/meelmate/scripts/meelmate-restart.sh ${MODE}"
else
  ssh "${HOST}" "bash -s -- ${MODE}" < "${ROOT}/meelmate-restart.sh"
fi
