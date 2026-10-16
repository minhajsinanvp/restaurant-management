#!/usr/bin/env bash
# Healthcheck of the `backup` service: unhealthy when the last run failed or the last
# successful backup is older than BACKUP_MAX_AGE_HOURS (default 26). Healthy before the
# first scheduled run (no status yet) so a fresh container is not flagged.
set -uo pipefail
BACKUP_DIR="${BACKUP_DIR:-/backups}"
MAX_AGE_H="${BACKUP_MAX_AGE_HOURS:-26}"
status_file="${BACKUP_DIR}/last_status"
if [[ ! -f "$status_file" ]]; then
  started="$(cat "${BACKUP_DIR}/.loop_started" 2>/dev/null || date -u +%s)"
  if (( ($(date -u +%s) - started) / 3600 >= MAX_AGE_H )); then
    echo "no backup has run in ${MAX_AGE_H}h since the service started"
    exit 1
  fi
  echo "no backup run yet"
  exit 0
fi
read -r verdict when rest < "$status_file"
if [[ "$verdict" != "ok" ]]; then
  echo "last backup failed at ${when}: ${rest}"
  exit 1
fi
last="$(cat "${BACKUP_DIR}/last_success" 2>/dev/null || echo 0)"
age_h=$(( ($(date -u +%s) - last) / 3600 ))
if (( age_h >= MAX_AGE_H )); then
  echo "last successful backup ${age_h}h ago (> ${MAX_AGE_H}h)"
  exit 1
fi
echo "ok: ${rest} (${age_h}h ago)"
