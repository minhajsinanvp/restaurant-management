from __future__ import annotations

from typing import Any

from django.db import IntegrityError, transaction

from apps.core.models import Tenant
from apps.sync.models import SyncTransaction


def ingest_transaction(
    *,
    tenant: Tenant,
    client_uuid: str,
    kind: str,
    payload: dict[str, Any],
) -> tuple[SyncTransaction, bool]:
    """
    Returns (row, created). Duplicate client_uuid → existing row, created=False.
    Conflict detection for stock oversell is deferred to Billing/Inventory.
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
