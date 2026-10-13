#!/usr/bin/env bash
# Restart Django API (Docker service `api`).
set -euo pipefail
cd "$(dirname "$0")"

echo "==> backend: rebuild + start api"
docker compose up -d --build api
# A failed migration must fail the deploy (set -e) — no `|| true`.
docker compose exec -T api python manage.py migrate --noinput
docker compose ps api
echo "==> health"
curl -sS -o /dev/null -w "HTTP %{http_code}\n" -I http://127.0.0.1:8000/health/ || true
