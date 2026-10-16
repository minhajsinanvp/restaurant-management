#!/usr/bin/env bash
# Restart unified frontend (Docker service `web` — /pos /kds /admin /superadmin).
set -euo pipefail
cd "$(dirname "$0")"

# Hosts switched to docker-compose.prod.yml (.env.prod present) must not start the dev
# compose stack (it publishes Postgres/Redis and uses another DB volume).
if [[ -f .env.prod ]]; then
  echo "This host runs docker-compose.prod.yml (.env.prod found)." >&2
  echo "Deploy: scripts/ci/deploy_staging.sh · one service: scripts/ops/compose.sh up -d --no-build <svc> (docs/v2/OPS.md)" >&2
  exit 1
fi

if [[ -z "${NEXT_PUBLIC_API_BASE:-}" ]]; then
  if [[ -f /home/meelmate/code/docker-compose.yml ]]; then
    export NEXT_PUBLIC_API_BASE=https://api.meelmate.in/api/v1
  else
    export NEXT_PUBLIC_API_BASE=http://127.0.0.1:8000/api/v1
  fi
fi

if [[ -z "${NEXT_PUBLIC_TENANT_BASE_DOMAIN:-}" ]] && [[ -f /home/meelmate/code/docker-compose.yml ]]; then
  export NEXT_PUBLIC_TENANT_BASE_DOMAIN=meelmate.in
fi

echo "==> frontend: rebuild + start web (API ${NEXT_PUBLIC_API_BASE}; tenant ${NEXT_PUBLIC_TENANT_BASE_DOMAIN:-unset})"
docker compose up -d --build web
docker compose ps web
