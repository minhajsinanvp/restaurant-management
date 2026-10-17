"""Orders models — see docs/v2/types/orders.md."""
from __future__ import annotations

from django.db import models

from apps.core.models import TenantAwareModel


class Order(TenantAwareModel):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        IN_KITCHEN = "in_kitchen", "In kitchen"
        READY = "ready", "Ready"
        SERVED = "served", "Served"
        BILLED = "billed", "Billed"
        CANCELLED = "cancelled", "Cancelled"

    number = models.CharField(max_length=32)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.OPEN
    )
    branch = models.ForeignKey(
        "core.Branch",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="orders",
    )
    table_label = models.CharField(max_length=64, blank=True, default="")
    table = models.ForeignKey(
        "tables.Table",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="orders",
    )
    client_uuid = models.UUIDField(null=True, blank=True)
    notes = models.TextField(blank=True, default="")
    invoice = models.ForeignKey(
        "billing.Invoice",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="orders",
    )

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "number"], name="orders_order_tenant_number_uniq"
            ),
            models.UniqueConstraint(
                fields=["tenant", "client_uuid"],
                name="orders_order_tenant_client_uuid_uniq",
                condition=models.Q(client_uuid__isnull=False),
            ),
        ]
        # list_orders (status / active, newest first), KDS live orders, day report open
        # orders; branch-scoped floor + cashdesk counts; order history without filters.
        indexes = [
            models.Index(fields=["tenant", "status", "created_at"], name="ord_order_t_status_created"),
            models.Index(
                fields=["tenant", "branch", "status", "created_at"], name="ord_order_t_br_status_created"
            ),
            models.Index(fields=["tenant", "created_at"], name="ord_order_t_created"),
        ]

    def __str__(self) -> str:
        return f"{self.tenant.slug}:{self.number}"


class OrderLine(TenantAwareModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PREPARING = "preparing", "Preparing"
        READY = "ready", "Ready"
        SERVED = "served", "Served"
        VOID = "void", "Void"

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="lines")
    menu_item = models.ForeignKey(
        "catalog.MenuItem", on_delete=models.PROTECT, related_name="order_lines"
    )
    variant = models.ForeignKey(
        "catalog.MenuItemVariant",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="order_lines",
    )
    name_snapshot = models.CharField(max_length=255)
    quantity = models.DecimalField(max_digits=12, decimal_places=3, default=1)
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.PENDING
    )
    kitchen_note = models.CharField(max_length=255, blank=True, default="")
    # Optional seat / guest label for split-bill (software)
    seat = models.CharField(max_length=32, blank=True, default="")
    invoice = models.ForeignKey(
        "billing.Invoice",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="order_lines",
    )
    void_reason = models.CharField(max_length=255, blank=True, default="")
    # Chosen modifier options, snapshotted at add time (modifiers.md):
    # [{option_id, group_id, group_name, name, price}] — ``unit_price`` already includes them.
    # db_default keeps inserts from pre-migration code working during a rolling deploy.
    modifiers = models.JSONField(default=list, blank=True, db_default=[])

    class Meta:
        ordering = ["created_at"]
        # KDS fired lines (status preparing/ready) + void reports (status=void, updated_at window).
        indexes = [
            models.Index(fields=["tenant", "status", "updated_at"], name="ord_line_t_status_updated"),
        ]

    def __str__(self) -> str:
        return self.name_snapshot
