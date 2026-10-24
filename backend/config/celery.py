from __future__ import annotations

import os

from celery import Celery
from celery.schedules import crontab

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

app = Celery("meelmate")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()

# Beat schedule (UTC). Every task is idempotent, so a missed or doubled run is harmless.
# Worker: `celery -A config worker`; beat: `celery -A config beat` (ops wires the containers).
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
    # biometric.md — device debug log retention (BIOMETRIC_REQUEST_LOG_DAYS, default 7).
    "biometric-purge-request-logs": {
        "task": "apps.biometric.tasks.purge_device_request_logs",
        "schedule": crontab(hour=21, minute=45),  # 03:15 IST
    },
}
