#!/usr/bin/env bash
# After `git pull` (or this script pulls for you): rebuild API + web + reload Caddy.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "${ROOT}"

if [[ "${SKIP_PULL:-0}" != "1" ]] && [[ -d .git ]]; then
  BRANCH="${DEPLOY_BRANCH:-$(git rev-parse --abbrev-ref HEAD)}"
  echo "==> git pull --ff-only origin ${BRANCH}"
  git fetch origin "${BRANCH}"
  git pull --ff-only origin "${BRANCH}"
fi

# Droplet production defaults for Next build args (compose web service)
if [[ -z "${NEXT_PUBLIC_API_BASE:-}" ]] && [[ -f /home/meelmate/code/docker-compose.yml ]]; then
  export NEXT_PUBLIC_API_BASE=https://api.meelmate.in/api/v1
fi
if [[ -z "${NEXT_PUBLIC_TENANT_BASE_DOMAIN:-}" ]] && [[ -f /home/meelmate/code/docker-compose.yml ]]; then
  export NEXT_PUBLIC_TENANT_BASE_DOMAIN=meelmate.in
fi

"${ROOT}/backend_restart.sh"
"${ROOT}/frontend_restart.sh"

if command -v systemctl >/dev/null 2>&1 && systemctl is-active --quiet caddy 2>/dev/null; then
  echo "==> reload caddy"
  # CI runs as meelmate — needs: meelmate ALL=(root) NOPASSWD: /usr/bin/systemctl reload caddy
  if sudo -n systemctl reload caddy 2>/dev/null; then
    :
  elif systemctl reload caddy 2>/dev/null; then
    :
  else
    echo "==> warn: caddy reload skipped (need sudo NOPASSWD for systemctl reload caddy)"
  fi
else
  echo "==> skip caddy (not running here)"
fi

echo "==> all"
docker compose ps
echo "==> done. Hub: https://meelmate.in/  Superadmin: https://meelmate.in/superadmin/login"
