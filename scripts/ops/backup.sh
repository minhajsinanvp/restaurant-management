#!/usr/bin/env bash
# Back up the MeelMate database (+ uploaded media) — docs/v2/OPS.md "Backups".
#
#   backup.sh [--tag NAME] [--no-media] [--no-upload] [--no-prune]
#
# Writes into $BACKUP_DIR (default /backups):
#   db/<prefix>-<db>-<UTCSTAMP>[-tag].dump         pg_dump -Fc (verified with pg_restore --list)
#   db/<...>.dump.sha256
#   media/<prefix>-media-<UTCSTAMP>[-tag].tar.gz   when $BACKUP_MEDIA_DIR has files
#   last_success                                   status line read by backup_health.sh
# Local copies older than $BACKUP_RETENTION_DAYS (default 14) are pruned; the newest dump is
# always kept. When $BACKUP_S3_BUCKET is set the files are uploaded to S3-compatible storage
# (DigitalOcean Spaces / AWS S3 / MinIO; scripts/ops/s3.py) under $BACKUP_S3_PREFIX.
#
# Env: PGHOST PGPORT PGUSER PGPASSWORD PGDATABASE (libpq), BACKUP_DIR, BACKUP_PREFIX,
#      BACKUP_RETENTION_DAYS, BACKUP_MEDIA_DIR, BACKUP_S3_* (see s3.py),
#      BACKUP_S3_RETENTION_DAYS (optional remote prune), BACKUP_HEARTBEAT_URL (optional).
# Exit status is non-zero when any step fails (a local dump that succeeded is kept).
set -Eeuo pipefail  # -E: the ERR trap below also fires inside functions
OPS_SCRIPT=backup
# shellcheck source=lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

TAG="" WITH_MEDIA=1 WITH_UPLOAD=1 WITH_PRUNE=1
while (($#)); do
  case "$1" in
    --tag) TAG="${2:?--tag needs a value}"; shift ;;
    --no-media) WITH_MEDIA=0 ;;
    --no-upload) WITH_UPLOAD=0 ;;
    --no-prune) WITH_PRUNE=0 ;;
    -h|--help) sed -n '2,22p' "$0"; exit 0 ;;
    *) die "unknown arg: $1" ;;
  esac
  shift
done
[[ -z "$TAG" || "$TAG" =~ ^[A-Za-z0-9_-]{1,40}$ ]] || die "--tag must be [A-Za-z0-9_-]{1,40}"

need pg_dump
need pg_restore
DB="${PGDATABASE:?set PGDATABASE}"
RETENTION="${BACKUP_RETENTION_DAYS:-14}"
[[ "$RETENTION" =~ ^[0-9]+$ ]] || die "BACKUP_RETENTION_DAYS must be an integer"
MEDIA_DIR="${BACKUP_MEDIA_DIR:-}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
SUFFIX="${TAG:+-$TAG}"

mkdir -p "${BACKUP_DIR}/db" "${BACKUP_DIR}/media"
umask 077  # dumps contain customer data

# Kernel lock (released automatically if this process dies), shared by the backup service
# and one-off runs (pre-deploy backup) through the same bind-mounted directory.
LOCK="${BACKUP_DIR}/.backup.lock"
exec 9>"$LOCK"
flock -n 9 || die "another backup is running (${LOCK})"
TMP_FILES=()
cleanup() {
  local f
  for f in "${TMP_FILES[@]:-}"; do [[ -n "$f" ]] && rm -f "$f"; done
  return 0
}
trap cleanup EXIT

FAILED=()
started=$(date +%s)
on_error() {
  # set -e abort (pg_dump / pg_restore --list failed): record it and alert before exiting.
  log "FAILED at line $1"
  printf 'fail %s line-%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$1" > "${BACKUP_DIR}/last_status" || true
  [[ -n "${BACKUP_HEARTBEAT_URL:-}" ]] && ping_url "${BACKUP_HEARTBEAT_URL%/}/fail"
  return 0
}
trap 'on_error $LINENO' ERR

# --- database --------------------------------------------------------------
DUMP="${BACKUP_DIR}/db/${BACKUP_PREFIX}-${DB}-${STAMP}${SUFFIX}.dump"
TMP="${DUMP}.partial"
TMP_FILES+=("$TMP")
log "pg_dump ${DB}@${PGHOST:-local} -> ${DUMP}"
pg_dump --format=custom --compress=6 --no-password --file="$TMP" "$DB"
# A dump that pg_restore cannot list is not a backup.
pg_restore --list "$TMP" >/dev/null
mv "$TMP" "$DUMP"
(cd "$(dirname "$DUMP")" && sha256sum "$(basename "$DUMP")" > "$(basename "$DUMP").sha256")
log "db ok: $(human_size "$DUMP") $(cut -c1-12 "${DUMP}.sha256")"

# --- media -----------------------------------------------------------------
MEDIA_TGZ=""
if [[ "$WITH_MEDIA" == "1" && -n "$MEDIA_DIR" ]]; then
  if [[ -d "$MEDIA_DIR" ]] && [[ -n "$(find "$MEDIA_DIR" -type f -print -quit 2>/dev/null)" ]]; then
    MEDIA_TGZ="${BACKUP_DIR}/media/${BACKUP_PREFIX}-media-${STAMP}${SUFFIX}.tar.gz"
    TMP_FILES+=("${MEDIA_TGZ}.partial")
    log "media ${MEDIA_DIR} -> ${MEDIA_TGZ}"
    if tar -C "$MEDIA_DIR" -czf "${MEDIA_TGZ}.partial" . && mv "${MEDIA_TGZ}.partial" "$MEDIA_TGZ"; then
      (cd "$(dirname "$MEDIA_TGZ")" && sha256sum "$(basename "$MEDIA_TGZ")" > "$(basename "$MEDIA_TGZ").sha256")
      log "media ok: $(human_size "$MEDIA_TGZ")"
    else
      FAILED+=("media"); MEDIA_TGZ=""
    fi
  else
    log "media: ${MEDIA_DIR} empty or missing, skipped"
  fi
fi

# --- offsite upload ----------------------------------------------------------
if [[ "$WITH_UPLOAD" == "1" ]] && s3_enabled; then
  remote="${BACKUP_S3_PREFIX:-meelmate}"
  uploads=("$DUMP" "${DUMP}.sha256")
  [[ -n "$MEDIA_TGZ" ]] && uploads+=("$MEDIA_TGZ" "${MEDIA_TGZ}.sha256")
  for f in "${uploads[@]}"; do
    kind=db; [[ "$f" == *"/media/"* ]] && kind=media
    if s3 upload "$f" "${remote}/${kind}/$(basename "$f")"; then :; else FAILED+=("upload:$(basename "$f")"); fi
  done
  if [[ -n "${BACKUP_S3_RETENTION_DAYS:-}" ]]; then
    s3 prune "${remote}/" "${BACKUP_S3_RETENTION_DAYS}" || FAILED+=("s3-prune")
  fi
elif [[ "$WITH_UPLOAD" == "1" ]]; then
  log "offsite upload disabled (BACKUP_S3_BUCKET unset) — local copies only"
fi

# --- local retention ---------------------------------------------------------
prune_local() {
  local dir="$1" pattern="$2" newest f
  newest="$(ls -1 "$dir"/$pattern 2>/dev/null | sort | tail -1 || true)"
  while IFS= read -r f; do
    [[ -z "$f" || "$f" == "$newest" ]] && continue
    rm -f -- "$f" "${f}.sha256"
    log "pruned $(basename "$f")"
  done < <(find "$dir" -maxdepth 1 -type f -name "$pattern" -mtime +"$RETENTION" 2>/dev/null)
}
if [[ "$WITH_PRUNE" == "1" ]]; then
  prune_local "${BACKUP_DIR}/db" "${BACKUP_PREFIX}-*.dump"
  prune_local "${BACKUP_DIR}/media" "${BACKUP_PREFIX}-media-*.tar.gz"
fi

trap - ERR
elapsed=$(( $(date +%s) - started ))
if ((${#FAILED[@]})); then
  log "FAILED steps: ${FAILED[*]} (db dump kept: ${DUMP})"
  printf 'fail %s %s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$(basename "$DUMP")" "${FAILED[*]}" > "${BACKUP_DIR}/last_status"
  [[ -n "${BACKUP_HEARTBEAT_URL:-}" ]] && ping_url "${BACKUP_HEARTBEAT_URL%/}/fail"
  exit 1
fi
printf 'ok %s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$(basename "$DUMP")" > "${BACKUP_DIR}/last_status"
date -u +%s > "${BACKUP_DIR}/last_success"
ping_url "${BACKUP_HEARTBEAT_URL:-}"
log "backup done in ${elapsed}s"
echo "$DUMP"
