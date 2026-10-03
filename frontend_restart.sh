#!/usr/bin/env bash
# Restart unified frontend (Docker service `web` — /pos /kds /admin /superadmin).
set -euo pipefail
cd "$(dirname "$0")"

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
