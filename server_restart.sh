#!/usr/bin/env bash
# After `git pull` (or this script pulls for you): rebuild API + web + reload Caddy.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "${ROOT}"

if [[ "${SKIP_PULL:-0}" != "1" ]] && [[ -d .git ]]; then
  echo "==> git pull --ff-only"
  git pull --ff-only
fi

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
echo "==> done. Superadmin: https://meelmate.in/superadmin/login"
