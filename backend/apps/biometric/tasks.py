"""Biometric background jobs (Celery) — schedule in ``config/celery.py``. Idempotent."""
from __future__ import annotations

from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.utils import timezone


@shared_task(name="apps.biometric.tasks.purge_device_request_logs")
def purge_device_request_logs() -> int:
    """Device debug log older than BIOMETRIC_REQUEST_LOG_DAYS (default 7) — biometric.md."""
    from apps.biometric.models import DeviceRequestLog

    days = int(getattr(settings, "BIOMETRIC_REQUEST_LOG_DAYS", 7))
    deleted, _ = DeviceRequestLog.objects.filter(created_at__lt=timezone.now() - timedelta(days=days)).delete()
    return deleted
