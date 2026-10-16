#!/usr/bin/env bash
# Restart Django API (Docker service `api`).
set -euo pipefail
cd "$(dirname "$0")"

# Hosts switched to docker-compose.prod.yml (.env.prod present) must not start the dev
# compose stack (it publishes Postgres/Redis and uses another DB volume).
if [[ -f .env.prod ]]; then
  echo "This host runs docker-compose.prod.yml (.env.prod found)." >&2
  echo "Deploy: scripts/ci/deploy_staging.sh · one service: scripts/ops/compose.sh up -d --no-build <svc> (docs/v2/OPS.md)" >&2
  exit 1
fi

echo "==> backend: rebuild + start api"
docker compose up -d --build api
# A failed migration must fail the deploy (set -e) — no `|| true`.
docker compose exec -T api python manage.py migrate --noinput
docker compose ps api
echo "==> health"
curl -sS -o /dev/null -w "HTTP %{http_code}\n" -I http://127.0.0.1:8000/health/ || true
