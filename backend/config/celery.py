from __future__ import annotations

import os
from pathlib import Path

from celery import Celery, bootsteps
from celery.schedules import crontab

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

app = Celery("meelmate")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()

# Worker liveness for the container health check (docker-compose.prod.yml): the worker's own
# timer touches this file; the check only reads its age. `celery inspect ping` started a new
# Python + Django process for every check (3-5 s of the droplet's one CPU each minute).
WORKER_ALIVE_FILE = Path(os.environ.get("CELERY_WORKER_ALIVE_FILE", "/tmp/celery-worker-alive"))
WORKER_ALIVE_SECONDS = 30.0


class WorkerAliveFile(bootsteps.StartStopStep):
    """Touch WORKER_ALIVE_FILE every WORKER_ALIVE_SECONDS while the worker's event loop runs."""

    requires = {"celery.worker.components:Timer"}

    def __init__(self, parent, **kwargs):
        super().__init__(parent, **kwargs)
        self.tref = None

    def start(self, parent):
        WORKER_ALIVE_FILE.touch()
        self.tref = parent.timer.call_repeatedly(
            WORKER_ALIVE_SECONDS, WORKER_ALIVE_FILE.touch, priority=10
        )

    def stop(self, parent):
        if self.tref is not None:
            self.tref.cancel()
            self.tref = None
        WORKER_ALIVE_FILE.unlink(missing_ok=True)


app.steps["worker"].add(WorkerAliveFile)

# Beat schedule (UTC). Every task is idempotent, so a missed or doubled run is harmless.
# Production runs beat inside the worker (`celery -A config worker -B`, docker-compose.prod.yml);
# dev: `celery -A config worker` + `celery -A config beat` (docker-compose.yml profile celery).
app.conf.timezone = "UTC"
app.conf.beat_schedule = {
    # tenant-lifecycle.md — trial → expired (read-only), audited.
    "core-expire-trials": {
        "task": "apps.core.tasks.expire_trials",
        "schedule": crontab(minute=0),  # hourly
    },
    # auth.md — expired per-device tokens + legacy keys past the TTL.
    "core-purge-expired-auth-tokens": {
        "task": "apps.core.tasks.purge_expired_auth_tokens",
        "schedule": crontab(hour=21, minute=15),  # 02:45 IST
    },
    # Offline-sync idempotency records older than IDEMPOTENCY_RETENTION_DAYS (default 30).
    "core-purge-idempotency-records": {
        "task": "apps.core.tasks.purge_idempotency_records",
        "schedule": crontab(hour=21, minute=30),  # 03:00 IST
    },
    # low-stock-alerts.md — hourly; each shop fires once at its local LOW_STOCK_DIGEST_LOCAL_HOUR.
    "inventory-low-stock-digest": {
        "task": "apps.inventory.tasks.low_stock_digest",
        "schedule": crontab(minute=5),
    },
    # promote-item.md — promotions past the shop's day end (05:00) are closed + audited.
    "catalog-end-expired-promotions": {
        "task": "apps.catalog.tasks.end_expired_promotions",
        "schedule": crontab(minute=7),  # hourly
    },
    # biometric.md — device debug log retention (BIOMETRIC_REQUEST_LOG_DAYS, default 7).
    "biometric-purge-request-logs": {
        "task": "apps.biometric.tasks.purge_device_request_logs",
        "schedule": crontab(hour=21, minute=45),  # 03:15 IST
    },
}
