"""Tables models — see docs/v2/types/tables.md."""
from __future__ import annotations

from django.db import models

from apps.core.models import TenantAwareModel


class Table(TenantAwareModel):
    class Status(models.TextChoices):
        FREE = "free", "Free"
        OCCUPIED = "occupied", "Occupied"
        RESERVED = "reserved", "Reserved"
        BLOCKED = "blocked", "Blocked"

    branch = models.ForeignKey(
        "core.Branch",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="tables",
    )
    code = models.SlugField(max_length=32)
    name = models.CharField(max_length=128, blank=True, default="")
    capacity = models.PositiveSmallIntegerField(default=4)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.FREE
    )
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["sort_order", "code"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "branch", "code"],
                name="tables_table_tenant_branch_code_uniq",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.tenant.slug}:{self.code}"

    @property
    def display_name(self) -> str:
        return self.name or self.code


class Reservation(TenantAwareModel):
    class Status(models.TextChoices):
        BOOKED = "booked", "Booked"
        SEATED = "seated", "Seated"
        CANCELLED = "cancelled", "Cancelled"
        NO_SHOW = "no_show", "No show"

    table = models.ForeignKey(
        Table,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reservations",
    )
    branch = models.ForeignKey(
        "core.Branch",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="reservations",
    )
    guest_name = models.CharField(max_length=128)
    party_size = models.PositiveSmallIntegerField(default=2)
    starts_at = models.DateTimeField()
    notes = models.CharField(max_length=255, blank=True, default="")
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.BOOKED
    )

    class Meta:
        ordering = ["starts_at"]

    def __str__(self) -> str:
        return f"{self.guest_name}@{self.starts_at}"
