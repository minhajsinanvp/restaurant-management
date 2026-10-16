#!/usr/bin/env bash
# Restore drill: prove the latest backup restores and the app can run on it.
# docs/v2/OPS.md "Restore drill". Exit 0 = backup is good; non-zero = investigate now.
#
#   restore_test.sh [DUMP|latest|s3:latest|s3:<key>] [--keep] [--no-migrate]
#
# 1. restore DUMP (default: newest local dump) into a scratch DB restore_test_<stamp>
#    (scripts/ops/restore.sh — never the live DB)
# 2. SQL sanity: table count == tables in the archive, tenants >= RESTORE_TEST_MIN_TENANTS
#    (default 1), invoice / order / user / migration counts (compared with the live DB, info)
# 3. Django against the scratch DB (DJANGO_DB_NAME, verified before anything runs):
#    showmigrations (unapplied count), migrate (applies migrations newer than the dump —
#    what a real restore needs; skip with --no-migrate), then no unapplied migrations and
#    `manage.py check --database default`
# 4. drop the scratch DB (unless --keep); write $BACKUP_DIR/last_restore_test;
#    ping $RESTORE_TEST_HEARTBEAT_URL on success / <url>/fail on failure.
set -euo pipefail
OPS_SCRIPT=restore_test
# shellcheck source=lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

DUMP="latest" KEEP=0 MIGRATE=1
while (($#)); do
  case "$1" in
    --keep) KEEP=1 ;;
    --no-migrate) MIGRATE=0 ;;
    -h|--help) sed -n '2,18p' "$0"; exit 0 ;;
    -*) die "unknown flag: $1" ;;
    *) DUMP="$1" ;;
  esac
  shift
done
need psql
need pg_restore
MIN_TENANTS="${RESTORE_TEST_MIN_TENANTS:-1}"
SCRATCH="${RESTORE_TEST_DB:-restore_test_$(date -u +%Y%m%d%H%M%S)}"
valid_db_name "$SCRATCH" || die "bad scratch DB name: $SCRATCH"
[[ "$SCRATCH" != "$LIVE_DB" ]] || die "scratch DB name equals the live DB ($LIVE_DB)"

if [[ "$DUMP" == "latest" ]]; then
  DUMP="$(latest_dump)"
  [[ -n "$DUMP" ]] || die "no dumps in ${BACKUP_DIR}/db (run backup.sh first)"
fi

FAILURES=()
fail() { log "FAIL: $*"; FAILURES+=("$*"); }
finish() {
  local rc=$?
  if ((KEEP == 0)) && db_exists "$SCRATCH" 2>/dev/null; then
    psql_admin -c "DROP DATABASE IF EXISTS \"${SCRATCH}\"" >/dev/null 2>&1 && log "dropped ${SCRATCH}" \
      || log "warn: could not drop ${SCRATCH}"
  elif ((KEEP)); then
    log "kept ${SCRATCH} (--keep): drop it with: psql -d postgres -c 'DROP DATABASE ${SCRATCH}'"
  fi
  local verdict=ok
  if ((rc != 0)) || ((${#FAILURES[@]})); then verdict=fail; fi
  mkdir -p "$BACKUP_DIR" 2>/dev/null || true
  printf '%s %s %s %s\n' "$verdict" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$(basename "${DUMP:-none}")" "${FAILURES[*]:-}" \
    > "${BACKUP_DIR}/last_restore_test" 2>/dev/null || true
  if [[ "$verdict" == ok ]]; then
    ping_url "${RESTORE_TEST_HEARTBEAT_URL:-}"
    log "RESTORE TEST PASSED ($(basename "${DUMP:-?}"))"
  else
    [[ -n "${RESTORE_TEST_HEARTBEAT_URL:-}" ]] && ping_url "${RESTORE_TEST_HEARTBEAT_URL%/}/fail"
    log "RESTORE TEST FAILED: ${FAILURES[*]:-exit $rc}"
    ((rc != 0)) || rc=1
  fi
  exit "$rc"
}
trap finish EXIT

started=$(date +%s)
log "restoring $(basename "$DUMP") into scratch DB ${SCRATCH}"
bash "${OPS_DIR}/restore.sh" "$DUMP" "$SCRATCH"

# Resolve s3: / latest the same way restore.sh did, for the archive table count.
ARCHIVE="$DUMP"
if [[ -f "$ARCHIVE" ]]; then
  archive_tables="$(pg_restore --list "$ARCHIVE" | grep -cE '^[0-9]+; [0-9]+ [0-9]+ TABLE public ' || true)"
else
  archive_tables=""
fi

# --- SQL sanity ----------------------------------------------------------------
q() { psql_db "$1" -c "$2" 2>/dev/null || echo "ERR"; }
count() { q "$1" "SELECT count(*) FROM $2"; }

restored_tables="$(q "$SCRATCH" "SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'")"
log "tables: restored=${restored_tables} archive=${archive_tables:-?}"
if [[ -n "$archive_tables" && "$restored_tables" != "$archive_tables" ]]; then
  fail "table count ${restored_tables} != archive ${archive_tables}"
fi

declare -A LIVE_COUNTS=()
live_ok=0
db_exists "$LIVE_DB" && live_ok=1
for table in core_tenant core_user billing_invoice billing_payment orders_order django_migrations; do
  restored="$(count "$SCRATCH" "$table")"
  live="-"
  ((live_ok)) && live="$(count "$LIVE_DB" "$table")"
  LIVE_COUNTS[$table]="$live"
  log "  ${table}: restored=${restored} live_now=${live}"
  [[ "$restored" == "ERR" ]] && fail "cannot read ${table} in the restored DB"
done
tenants="$(count "$SCRATCH" core_tenant)"
if [[ "$tenants" =~ ^[0-9]+$ ]] && ((tenants < MIN_TENANTS)); then
  fail "only ${tenants} tenant(s) restored (RESTORE_TEST_MIN_TENANTS=${MIN_TENANTS})"
fi
# Gapless invoice numbering must survive the round trip: numbers stay unique per series.
dupes="$(q "$SCRATCH" "SELECT count(*) FROM (SELECT tenant_id, number FROM billing_invoice WHERE number IS NOT NULL AND number <> '' GROUP BY 1, 2 HAVING count(*) > 1) d")"
if [[ "$dupes" =~ ^[0-9]+$ ]]; then
  ((dupes == 0)) || fail "${dupes} duplicate invoice number(s) in the restored DB"
else
  log "  (invoice number check skipped: ${dupes})"
fi

# --- Django against the scratch DB -------------------------------------------
if [[ -f "$MANAGE_PY" ]] && command -v python3 >/dev/null; then
  dj() { DJANGO_DB_NAME="$SCRATCH" python3 "$MANAGE_PY" "$@"; }
  # Guard: refuse to run anything (migrate!) unless Django really points at the scratch DB.
  effective="$(dj shell -c "from django.db import connection; print(connection.settings_dict['NAME'])" 2>/dev/null | tail -1 || true)"
  if [[ "$effective" != "$SCRATCH" ]]; then
    fail "Django resolves DB '${effective:-?}', not the scratch DB (DJANGO_DB_NAME unsupported?) — skipped Django checks"
  else
    unapplied="$(dj showmigrations --plan 2>/dev/null | grep -c '^\[ \]' || true)"
    log "migrations not yet applied in the dump: ${unapplied}"
    if ((MIGRATE)) && [[ "$unapplied" != "0" ]]; then
      log "migrate (scratch DB only)"
      dj migrate --noinput >/dev/null || fail "migrate failed on the restored DB"
      unapplied="$(dj showmigrations --plan 2>/dev/null | grep -c '^\[ \]' || true)"
    fi
    if ((MIGRATE)) && [[ "$unapplied" != "0" ]]; then
      fail "${unapplied} unapplied migration(s) after migrate"
    fi
    dj check --database default >/dev/null 2>&1 || fail "manage.py check --database default failed"
    log "manage.py check: done"
  fi
else
  log "warn: ${MANAGE_PY} not found — Django checks skipped (run inside the backup service)"
fi

log "elapsed $(( $(date +%s) - started ))s"
