#!/usr/bin/env bash
# Entry point of the `backup` service (docker-compose.prod.yml): run backup.sh daily at
# BACKUP_HOUR:BACKUP_MINUTE in BACKUP_TZ, optionally followed by the weekly restore drill.
#
# Env: BACKUP_HOUR (default 3; a list like "3,15" backs up twice a day → RPO 12 h),
#      BACKUP_MINUTE (0), BACKUP_TZ (Asia/Kolkata),
#      BACKUP_ON_START=1 (also run right after the container starts),
#      RESTORE_TEST_WEEKDAY=0-6 (Mon=0; run restore_test.sh after that day's first backup;
#      empty = never; default 6 = Sunday), plus everything backup.sh / restore_test.sh read.
# A failed run is logged (and pinged to <heartbeat>/fail); the loop keeps going.
set -uo pipefail
OPS_SCRIPT=backup-loop
# shellcheck source=lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

HOUR="${BACKUP_HOUR:-3}"
MINUTE="${BACKUP_MINUTE:-0}"
ZONE="${BACKUP_TZ:-Asia/Kolkata}"
RESTORE_DAY="${RESTORE_TEST_WEEKDAY-6}"

trap 'log "stopping"; exit 0' TERM INT

seconds_until_next() {
  python3 - "$HOUR" "$MINUTE" "$ZONE" <<'PY'
import datetime as dt, sys, zoneinfo
hours = sorted({int(h) for h in sys.argv[1].replace(" ", "").split(",") if h != ""})
minute, zone = int(sys.argv[2]), sys.argv[3]
assert hours and all(0 <= h <= 23 for h in hours) and 0 <= minute <= 59, "bad BACKUP_HOUR/BACKUP_MINUTE"
tz = zoneinfo.ZoneInfo(zone)
now = dt.datetime.now(tz)
candidates = []
for day in (0, 1):
    base = (now + dt.timedelta(days=day)).replace(minute=minute, second=0, microsecond=0)
    candidates += [base.replace(hour=h) for h in hours]
nxt = min(c for c in candidates if c > now)
print(max(1, int((nxt - now).total_seconds())))
PY
}

today() { python3 -c "import datetime as d, zoneinfo, sys; n=d.datetime.now(zoneinfo.ZoneInfo(sys.argv[1])); print(n.weekday(), n.date())" "$ZONE"; }

run_once() {
  if bash "${OPS_DIR}/backup.sh"; then
    local weekday date marker="${BACKUP_DIR}/.restore_drill_date"
    read -r weekday date < <(today)
    if [[ -n "$RESTORE_DAY" && "$weekday" == "$RESTORE_DAY" && "$(cat "$marker" 2>/dev/null)" != "$date" ]]; then
      echo "$date" > "$marker"
      bash "${OPS_DIR}/restore_test.sh" latest || log "restore drill FAILED (see above)"
    fi
  else
    log "backup FAILED (see above); next attempt at the next scheduled time"
  fi
}

# Bad schedule config must crash-loop the container (visible), not sleep forever.
seconds_until_next >/dev/null || die "invalid BACKUP_HOUR='${HOUR}' / BACKUP_MINUTE='${MINUTE}' / BACKUP_TZ='${ZONE}'"
mkdir -p "$BACKUP_DIR"
date -u +%s > "${BACKUP_DIR}/.loop_started"  # backup_health.sh: "never ran" is only OK for a day
log "backup schedule: daily at hour(s) ${HOUR}, minute ${MINUTE}, ${ZONE}; restore drill weekday=${RESTORE_DAY:-never}; dir=${BACKUP_DIR}"
[[ "${BACKUP_ON_START:-0}" == "1" ]] && run_once

while true; do
  wait_s="$(seconds_until_next)" || wait_s=3600
  log "next backup in ${wait_s}s"
  sleep "$wait_s" &
  wait $!
  run_once
done
