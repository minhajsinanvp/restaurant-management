"""Core background jobs (Celery) — schedule in ``config/celery.py``.

All tasks are idempotent and safe to run twice / concurrently; tests call them directly.
Contracts: docs/v2/types/tenant-lifecycle.md (trial expiry), auth.md (token purge),
offline sync (idempotency retention).
"""
from __future__ import annotations

import logging

from celery import shared_task
from django.conf import settings
from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)


@shared_task(name="apps.core.tasks.expire_trials")
def expire_trials() -> dict:
    """``trial`` shops past ``trial_ends_at`` → ``expired`` (read-only), one AuditLog each."""
    from apps.audit.services import record_audit
    from apps.core.models import Tenant

    now = timezone.now()
    candidates = list(
        Tenant.objects.filter(status=Tenant.Status.TRIAL, trial_ends_at__lte=now).values_list(
            "pk", flat=True
        )
    )
    expired: list[str] = []
    for pk in candidates:
        with transaction.atomic():
            tenant = (
                Tenant.objects.select_for_update()
                .filter(pk=pk, status=Tenant.Status.TRIAL, trial_ends_at__lte=now)
                .first()
            )
            if tenant is None:  # extended / activated / handled by a concurrent run
                continue
            tenant.status = Tenant.Status.EXPIRED
            tenant.save(update_fields=["status"])
            record_audit(
                action="tenant.trial_expired",
                tenant=tenant,
                object_type="tenant",
                object_id=str(tenant.pk),
                payload={
                    "from": Tenant.Status.TRIAL,
                    "to": Tenant.Status.EXPIRED,
                    "trial_ends_at": tenant.trial_ends_at.isoformat() if tenant.trial_ends_at else "",
                },
            )
            expired.append(tenant.slug)
    if expired:
        logger.info("expire_trials expired=%s", ",".join(expired))
    return {"expired": len(expired), "slugs": expired}


@shared_task(name="apps.core.tasks.purge_expired_auth_tokens")
def purge_expired_auth_tokens() -> dict:
    """Delete expired per-device tokens (and legacy DRF keys past the TTL).

    Handoff codes and manager-approval tokens live only in the cache with a TTL (60 s /
    120 s), so there is nothing to purge for them.
    """
    from apps.core.authentication import purge_expired_tokens

    result = purge_expired_tokens()
    logger.info("purge_expired_auth_tokens %s", result)
    return result


@shared_task(name="apps.core.tasks.purge_idempotency_records")
def purge_idempotency_records(days: int | None = None) -> dict:
    """Drop old offline-sync idempotency records via ``apps.sync`` when it provides the service."""
    days = int(days or getattr(settings, "IDEMPOTENCY_RETENTION_DAYS", 30))
    try:
        from apps.sync import services as sync_services
    except ImportError:
        return {"skipped": True, "reason": "apps.sync not installed"}
    purge = getattr(sync_services, "purge_old_idempotency_records", None)
    if purge is None:
        return {"skipped": True, "reason": "purge_old_idempotency_records not available"}
    try:
        deleted = purge(days)
    except ValueError as exc:  # service refuses days < 1
        logger.warning("purge_idempotency_records refused days=%s: %s", days, exc)
        return {"skipped": True, "reason": str(exc)}
    logger.info("purge_idempotency_records days=%s deleted=%s", days, deleted)
    return {"skipped": False, "days": days, "deleted": deleted}
