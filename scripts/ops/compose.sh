#!/usr/bin/env bash
# docker compose for the production stack, from anywhere in the repo:
#
#   scripts/ops/compose.sh ps
#   scripts/ops/compose.sh logs -f --tail 200 api worker
#   scripts/ops/compose.sh exec backup bash /opt/ops/backup.sh --tag manual
#   scripts/ops/compose.sh exec backup bash /opt/ops/restore_test.sh
#   scripts/ops/compose.sh run --rm --no-deps api python manage.py shell
#
# COMPOSE_FILE / ENV_FILE override the defaults (docker-compose.prod.yml / .env.prod).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
COMPOSE_FILE="${COMPOSE_FILE:-${ROOT}/docker-compose.prod.yml}"
ENV_FILE="${ENV_FILE:-${ROOT}/.env.prod}"
[[ -f "$ENV_FILE" ]] || { echo "missing ${ENV_FILE} (cp .env.prod.example .env.prod)" >&2; exit 1; }
cd "$ROOT"
# Same project name as scripts/ci/deploy_staging.sh (COMPOSE_PROJECT_NAME in .env.prod).
PROJECT="$(grep -E '^COMPOSE_PROJECT_NAME=' "$ENV_FILE" | tail -1 | cut -d= -f2- || true)"
# Keep the release label of a manual `up` equal to the checked-out commit.
export SENTRY_RELEASE="${SENTRY_RELEASE:-$(git rev-parse --short HEAD 2>/dev/null || true)}"
exec docker compose -p "${PROJECT:-meelmate}" -f "$COMPOSE_FILE" --env-file "$ENV_FILE" "$@"
