#!/usr/bin/env bash
# Full restart: API + web + Caddy (if installed).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "${ROOT}"

"${ROOT}/backend_restart.sh"
"${ROOT}/frontend_restart.sh"

if command -v systemctl >/dev/null 2>&1 && systemctl is-active --quiet caddy 2>/dev/null; then
  echo "==> reload caddy"
  systemctl reload caddy
else
  echo "==> skip caddy (not running here)"
fi

echo "==> all"
docker compose ps
