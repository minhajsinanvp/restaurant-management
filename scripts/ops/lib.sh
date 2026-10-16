#!/usr/bin/env bash
# Shared helpers for scripts/ops/*.sh (sourced, not executed).
#
# The ops scripts run INSIDE the `backup` service of docker-compose.prod.yml (api image:
# Python + Django + Postgres 18 client + boto3), mounted read-only at /opt/ops. They use the
# standard libpq env (PGHOST, PGPORT, PGUSER, PGPASSWORD, PGDATABASE). See docs/v2/OPS.md.

OPS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKUP_DIR="${BACKUP_DIR:-/backups}"
BACKUP_PREFIX="${BACKUP_PREFIX:-meelmate}"
# The database the app serves. restore.sh refuses to overwrite it without --allow-live.
LIVE_DB="${LIVE_DB:-${POSTGRES_DB:-${PGDATABASE:-meelmate}}}"
MANAGE_PY="${MANAGE_PY:-/app/manage.py}"

log() { printf '%s [%s] %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "${OPS_SCRIPT:-ops}" "$*" >&2; }
die() { log "ERROR: $*"; exit 1; }
need() { command -v "$1" >/dev/null 2>&1 || die "missing tool: $1 (run inside the backup service: scripts/ops/compose.sh run --rm backup ...)"; }

# psql against the maintenance DB (CREATE/DROP/RENAME DATABASE must not run inside the target).
psql_admin() { psql -X -v ON_ERROR_STOP=1 -At -d "${PGADMIN_DB:-postgres}" "$@"; }
psql_db() { local db="$1"; shift; psql -X -v ON_ERROR_STOP=1 -At -d "$db" "$@"; }

db_exists() { [[ "$(psql_admin -c "SELECT 1 FROM pg_database WHERE datname = '$1'")" == "1" ]]; }

# Only plain identifiers: these names go into SQL.
valid_db_name() { [[ "$1" =~ ^[a-z_][a-z0-9_]{0,62}$ ]]; }

latest_dump() {
  # Newest DB dump by name (names embed a UTC timestamp, so lexical = chronological).
  { ls -1 "${BACKUP_DIR}/db/${BACKUP_PREFIX}"-*.dump 2>/dev/null || true; } | sort | tail -1
}

s3_enabled() { [[ -n "${BACKUP_S3_BUCKET:-}" ]]; }
s3() { python3 "${OPS_DIR}/s3.py" "$@"; }

human_size() { du -h "$1" 2>/dev/null | cut -f1; }

ping_url() {
  # Dead-man's-switch heartbeat (healthchecks.io / Better Stack style); never fails the caller.
  local url="$1"
  [[ -n "$url" ]] || return 0
  curl -fsS -m 10 --retry 3 -o /dev/null "$url" || log "warn: heartbeat ping failed"
}
