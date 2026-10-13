"""Print job queue for cafe agent — see docs/v2/types/print-jobs.md."""
from __future__ import annotations

import uuid

from django.db import models
from django.utils import timezone

from apps.core.models import TenantAwareModel


class PrintJob(TenantAwareModel):
    class Kind(models.TextChoices):
        BILL = "bill", "Bill"
        KOT = "kot", "KOT"
        CREDIT_NOTE = "credit_note", "Credit note"
        Z_REPORT = "z_report", "Z report"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PRINTING = "printing", "Printing"
        PRINTED = "printed", "Printed"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"

    kind = models.CharField(max_length=16, choices=Kind.choices)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.PENDING
    )
    payload = models.JSONField(default=dict)
    invoice = models.ForeignKey(
        "billing.Invoice",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="print_jobs",
    )
    order = models.ForeignKey(
        "orders.Order",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="print_jobs",
    )
    client_uuid = models.UUIDField(null=True, blank=True)
    device_label = models.CharField(max_length=128, blank=True, default="")
    error_message = models.CharField(max_length=512, blank=True, default="")
    printed_at = models.DateTimeField(null=True, blank=True)
    # Eligibility clock for agent poll / auto-timeout (reset on manual retry).
    queued_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["queued_at"]
        indexes = [
            models.Index(fields=["tenant", "status", "queued_at"]),
            models.Index(fields=["tenant", "status", "created_at"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "client_uuid"],
                name="printjobs_tenant_client_uuid_uniq",
                condition=models.Q(client_uuid__isnull=False),
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind}:{self.status}:{self.id}"


class PrintAgent(TenantAwareModel):
    """Cafe-side print agent presence — heartbeat so Admin knows who is live."""

    agent_id = models.SlugField(max_length=64)  # stable per cafe PC, e.g. counter-1
    device_label = models.CharField(max_length=128, blank=True, default="")
    transport = models.CharField(max_length=32, blank=True, default="")
    os_name = models.CharField(max_length=32, blank=True, default="")
    agent_version = models.CharField(max_length=32, blank=True, default="")
    printer_status = models.CharField(max_length=32, blank=True, default="online")
    meta = models.JSONField(default=dict, blank=True)
    last_seen = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-last_seen", "agent_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "agent_id"],
                name="printjobs_tenant_agent_id_uniq",
            ),
        ]
        indexes = [
            models.Index(fields=["tenant", "last_seen"]),
        ]

    def __str__(self) -> str:
        return f"{self.agent_id}:{self.last_seen}"
