"""
Offline sync skeleton.

Contract (Sprint 1): client generates UUID at creation time = idempotency key.
Batch endpoint accepts transactions; server dedups by client_uuid.
Full POS queue wiring lands with Billing module.
"""
from __future__ import annotations

import uuid

from django.db import models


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
