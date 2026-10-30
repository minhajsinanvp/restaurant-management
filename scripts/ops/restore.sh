#!/usr/bin/env bash
# Restore a pg_dump -Fc archive into a NAMED database — docs/v2/OPS.md "Restore".
#
#   restore.sh DUMP TARGET_DB [--replace] [--jobs N]
#   restore.sh DUMP LIVE_DB --allow-live [--jobs N]
#
# DUMP     a path, `latest` (newest in $BACKUP_DIR/db) or `s3:<key>` / `s3:latest`
#          (downloaded from $BACKUP_S3_BUCKET first).
# TARGET   must not exist, unless --replace (drops it first; never allowed for the live DB).
#
# The live database ($LIVE_DB, default $POSTGRES_DB / $PGDATABASE) is refused unless
# --allow-live. Even then it is never dropped: the dump is restored into
# <live>_restore_<stamp>, checked, then the live DB is renamed to <live>_pre_restore_<stamp>
# and the restored copy takes its name. Stop api / worker first (beat runs inside the worker)
# (scripts/ops/compose.sh stop api worker); other sessions are terminated.
set -euo pipefail
OPS_SCRIPT=restore
# shellcheck source=lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

DUMP="" TARGET="" REPLACE=0 ALLOW_LIVE=0 JOBS="${RESTORE_JOBS:-2}"
while (($#)); do
  case "$1" in
    --replace) REPLACE=1 ;;
    --allow-live) ALLOW_LIVE=1 ;;
    --jobs) JOBS="${2:?}"; shift ;;
    -h|--help) sed -n '2,17p' "$0"; exit 0 ;;
    -*) die "unknown flag: $1" ;;
    *) if [[ -z "$DUMP" ]]; then DUMP="$1"; elif [[ -z "$TARGET" ]]; then TARGET="$1"; else die "unexpected arg: $1"; fi ;;
  esac
  shift
done
[[ -n "$DUMP" && -n "$TARGET" ]] || die "usage: restore.sh DUMP TARGET_DB [--replace] [--allow-live] [--jobs N]"
valid_db_name "$TARGET" || die "target DB name must match ^[a-z_][a-z0-9_]{0,62}$: $TARGET"
[[ "$JOBS" =~ ^[0-9]+$ ]] || die "--jobs must be a number"
need pg_restore
need psql

IS_LIVE=0
[[ "$TARGET" == "$LIVE_DB" ]] && IS_LIVE=1
if ((IS_LIVE)) && ((ALLOW_LIVE == 0)); then
  die "refusing to restore into the live database '$LIVE_DB' without --allow-live (restore into another name, or see docs/v2/OPS.md)"
fi
if ((IS_LIVE)) && ((REPLACE)); then
  die "--replace is never allowed for the live database (--allow-live keeps the old copy instead)"
fi

# --- resolve the archive -----------------------------------------------------
TMPDIR_RESTORE=""
cleanup() { [[ -n "$TMPDIR_RESTORE" ]] && rm -rf "$TMPDIR_RESTORE"; return 0; }
trap cleanup EXIT
case "$DUMP" in
  latest)
    DUMP="$(latest_dump)"; [[ -n "$DUMP" ]] || die "no dumps in ${BACKUP_DIR}/db" ;;
  s3:*)
    s3_enabled || die "BACKUP_S3_BUCKET not set"
    key="${DUMP#s3:}"
    if [[ "$key" == "latest" ]]; then key="$(s3 latest "${BACKUP_S3_PREFIX:-meelmate}/db/" .dump)"; fi
    TMPDIR_RESTORE="$(mktemp -d)"
    s3 download "$key" "${TMPDIR_RESTORE}/$(basename "$key")"
    s3 download "${key}.sha256" "${TMPDIR_RESTORE}/$(basename "$key").sha256" || log "warn: no .sha256 for $key"
    DUMP="${TMPDIR_RESTORE}/$(basename "$key")" ;;
esac
[[ -f "$DUMP" ]] || die "dump not found: $DUMP"
if [[ -f "${DUMP}.sha256" ]]; then
  (cd "$(dirname "$DUMP")" && sha256sum -c --quiet "$(basename "$DUMP").sha256") || die "checksum mismatch: $DUMP"
  log "checksum ok"
else
  log "warn: no ${DUMP}.sha256, skipping checksum"
fi
pg_restore --list "$DUMP" >/dev/null || die "not a readable pg_dump custom archive: $DUMP"

restore_into() {
  local db="$1"
  log "createdb ${db}"
  psql_admin -c "CREATE DATABASE \"${db}\" TEMPLATE template0 ENCODING 'UTF8'" >/dev/null
  log "pg_restore $(basename "$DUMP") -> ${db} (jobs=${JOBS})"
  if ! pg_restore --no-owner --no-acl --exit-on-error --jobs="$JOBS" --dbname="$db" "$DUMP"; then
    log "pg_restore failed; dropping half-restored ${db}"
    psql_admin -c "DROP DATABASE IF EXISTS \"${db}\"" >/dev/null || true
    return 1
  fi
  local tables
  tables="$(psql_db "$db" -c "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'")"
  log "restored ${db}: ${tables} tables"
  [[ "$tables" -gt 0 ]] || { log "no tables restored"; return 1; }
}

terminate_sessions() {
  psql_admin -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$1' AND pid <> pg_backend_pid()" >/dev/null
}

if ((IS_LIVE == 0)); then
  if db_exists "$TARGET"; then
    ((REPLACE)) || die "database '$TARGET' already exists (use --replace to drop it first)"
    log "dropping existing ${TARGET} (--replace)"
    terminate_sessions "$TARGET"
    psql_admin -c "DROP DATABASE \"${TARGET}\"" >/dev/null
  fi
  restore_into "$TARGET"
  log "done: ${TARGET}"
  exit 0
fi

# --- live restore: restore aside, then swap names (old DB is kept) ------------
STAMP="$(date -u +%Y%m%d%H%M%S)"
STAGING="${LIVE_DB}_restore_${STAMP}"
ASIDE="${LIVE_DB}_pre_restore_${STAMP}"
valid_db_name "$STAGING" && valid_db_name "$ASIDE" || die "live DB name too long for the swap names"
restore_into "$STAGING"
if ! db_exists "$LIVE_DB"; then
  # Disaster recovery onto a fresh server: nothing to move aside.
  psql_admin -c "ALTER DATABASE \"${STAGING}\" RENAME TO \"${LIVE_DB}\"" >/dev/null
  log "done: ${LIVE_DB} created from $(basename "$DUMP")"
  exit 0
fi
log "swapping: ${LIVE_DB} -> ${ASIDE}, ${STAGING} -> ${LIVE_DB}"
terminate_sessions "$LIVE_DB"
psql_admin <<SQL >/dev/null
BEGIN;
ALTER DATABASE "${LIVE_DB}" RENAME TO "${ASIDE}";
ALTER DATABASE "${STAGING}" RENAME TO "${LIVE_DB}";
COMMIT;
SQL
log "done: ${LIVE_DB} restored from $(basename "$DUMP"); previous data kept as ${ASIDE} (drop it once verified)"
