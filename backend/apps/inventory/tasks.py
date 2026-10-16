"""Inventory background jobs (Celery) — schedule in ``config/celery.py``.

``low_stock_digest``: docs/v2/types/low-stock-alerts.md ("Daily digest").
"""
from __future__ import annotations

import logging
from zoneinfo import ZoneInfo

from celery import shared_task
from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)

DIGEST_ACTION = "inventory.low_stock.digest"
FEATURE_KEY = "inventory.stock"


def _local_now(tenant, now):
    try:
        tz = ZoneInfo(tenant.timezone or "Asia/Kolkata")
    except Exception:
        tz = ZoneInfo("Asia/Kolkata")
    return now.astimezone(tz)


def _already_sent(tenant, *, object_type: str, object_id: str, day_iso: str) -> bool:
    from apps.audit.models import AuditLog

    return AuditLog.objects.filter(
        tenant=tenant,
        action=DIGEST_ACTION,
        object_type=object_type,
        object_id=object_id,
        payload__date=day_iso,
    ).exists()


def digest_for_tenant(tenant, *, day_iso: str) -> int:
    """Send (log) + persist one digest per active branch — or one shop-wide digest when the
    shop has no active branch. Scopes with nothing low are skipped. Returns digests sent."""
    from apps.audit.services import record_audit
    from apps.core.models import Branch
    from apps.inventory.selectors import list_low_stock
    from apps.inventory.services import notify_low_stock_stub

    scopes: list[tuple[Branch | None, str, str]] = [
        (b, "branch", str(b.pk))
        for b in Branch.objects.filter(tenant=tenant, is_active=True).order_by("code")
    ] or [(None, "tenant", str(tenant.pk))]

    sent = 0
    for branch, object_type, object_id in scopes:
        if not list_low_stock(tenant, branch=branch).exists():
            continue
        if _already_sent(tenant, object_type=object_type, object_id=object_id, day_iso=day_iso):
            continue
        data = notify_low_stock_stub(tenant=tenant, branch=branch)
        if not data.get("count"):
            continue
        record_audit(
            action=DIGEST_ACTION,
            tenant=tenant,
            object_type=object_type,
            object_id=object_id,
            payload={
                "date": day_iso,
                "branch_id": str(branch.pk) if branch else None,
                "count": data["count"],
                "sample_names": list(data.get("sample_names") or []),
                "channel": data.get("channel", "log"),
                "queued": bool(data.get("queued", False)),
            },
        )
        sent += 1
    return sent


@shared_task(name="apps.inventory.tasks.low_stock_digest")
def low_stock_digest(force: bool = False) -> dict:
    """Hourly beat; per shop fires at ``LOW_STOCK_DIGEST_LOCAL_HOUR`` (default 8) local time.

    Only shops with full access (active / trial not ended) and ``inventory.stock`` enabled.
    Idempotent per (shop, branch, local date) through the AuditLog row it writes.
    """
    from apps.core.lifecycle import MODE_FULL, tenant_access
    from apps.core.models import Tenant

    hour = int(getattr(settings, "LOW_STOCK_DIGEST_LOCAL_HOUR", 8))
    now = timezone.now()
    tenants_checked = 0
    digests = 0
    for tenant in Tenant.objects.filter(
        status__in=[Tenant.Status.ACTIVE, Tenant.Status.TRIAL]
    ).select_related("plan"):
        if tenant_access(tenant, now=now)[0] != MODE_FULL:
            continue
        if not tenant.has_feature(FEATURE_KEY):
            continue
        local = _local_now(tenant, now)
        if not force and local.hour != hour:
            continue
        tenants_checked += 1
        try:
            digests += digest_for_tenant(tenant, day_iso=local.date().isoformat())
        except Exception:  # one shop must not stop the others
            logger.exception("low_stock_digest failed tenant=%s", tenant.slug)
    return {"tenants": tenants_checked, "digests": digests}
