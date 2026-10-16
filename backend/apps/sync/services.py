from __future__ import annotations

from datetime import timedelta
from typing import Any

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core.models import Tenant
from apps.sync.models import IdempotencyRecord, SyncTransaction

#: Default retention for idempotency records. Must exceed the longest time a POS device
#: can hold a sent-but-unacknowledged job (offline.md, Retention).
IDEMPOTENCY_RETENTION_DAYS = 30


def ingest_transaction(
    *,
    tenant: Tenant,
    client_uuid: str,
    kind: str,
    payload: dict[str, Any],
) -> tuple[SyncTransaction, bool]:
    """
    Legacy ledger (``POST /sync/transactions/``): store only, never applied.
    Returns (row, created). Duplicate client_uuid → existing row, created=False.
    Replays are made safe by ``apps.sync.idempotency`` on the real endpoints instead.
    """
    try:
        with transaction.atomic():
            row = SyncTransaction.objects.create(
                tenant=tenant,
                client_uuid=client_uuid,
                kind=kind,
                payload=payload,
                status=SyncTransaction.Status.ACCEPTED,
            )
        return row, True
    except IntegrityError:
        existing = SyncTransaction.objects.get(tenant=tenant, client_uuid=client_uuid)
        return existing, False


def purge_old_idempotency_records(days: int = IDEMPOTENCY_RETENTION_DAYS) -> int:
    """Delete idempotency records older than ``days`` across all shops; returns the count.

    Platform maintenance (Celery beat, daily). Not tenant-scoped on purpose: it only
    removes expired replay protection, never business data. ``days`` must be ≥ 1.
    """
    days = int(days)
    if days < 1:
        raise ValueError("days must be at least 1")
    cutoff = timezone.now() - timedelta(days=days)
    deleted, _ = IdempotencyRecord.objects.filter(created_at__lt=cutoff).delete()
    return deleted
