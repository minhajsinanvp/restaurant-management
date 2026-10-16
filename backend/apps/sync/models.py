"""
Offline sync.

- ``SyncTransaction``: legacy client ledger (``POST /sync/transactions/``), stored and
  deduped by ``(tenant, client_uuid)``, never applied. Kept for backward compatibility
  (React Native POS).
- ``IdempotencyRecord``: one applied keyed mutation (``Idempotency-Key`` header), written
  in the same transaction as the mutation by ``apps.sync.idempotency.idempotent``. A
  replay returns the stored response instead of applying twice. See docs/v2/types/offline.md.
"""
from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models

from apps.core.models import TenantManager


class SyncTransaction(models.Model):
    class Status(models.TextChoices):
        ACCEPTED = "accepted", "Accepted"
        DUPLICATE = "duplicate", "Duplicate"
        CONFLICT = "conflict", "Conflict"
        REJECTED = "rejected", "Rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="sync_transactions"
    )
    client_uuid = models.UUIDField()
    kind = models.CharField(max_length=64)  # e.g. "sale", "stock_adjust"
    payload = models.JSONField(default=dict)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.ACCEPTED
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("tenant", "client_uuid")
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.kind}:{self.client_uuid}"


class IdempotencyRecord(models.Model):
    """Stored outcome of a keyed mutation. Unique per ``(tenant, key)``.

    ``response_status`` is NULL only inside the transaction that is applying the
    mutation; other transactions never see that state (the row commits with the result
    or not at all). Only 2xx responses are kept.
    """

    id = models.BigAutoField(primary_key=True)
    tenant = models.ForeignKey(
        "core.Tenant", on_delete=models.CASCADE, related_name="idempotency_records"
    )
    key = models.CharField(max_length=128)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    method = models.CharField(max_length=8)
    path = models.CharField(max_length=512)
    view_name = models.CharField(max_length=128, blank=True, default="")
    request_hash = models.CharField(max_length=64)
    response_status = models.PositiveSmallIntegerField(null=True, blank=True)
    response_body = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = TenantManager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "key"], name="sync_idempotency_tenant_key_uniq"
            )
        ]
        indexes = [models.Index(fields=["created_at"], name="sync_idem_created_idx")]

    def __str__(self) -> str:
        return f"{self.method} {self.path} [{self.key}]"
