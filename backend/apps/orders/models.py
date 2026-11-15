"""Orders models — see docs/v2/types/orders.md."""
from __future__ import annotations

from decimal import Decimal

from django.db import models

from apps.billing.line_discounts import LineDiscountType
from apps.core.models import TenantAwareModel

# Line kitchen note ("Less spicy, No onion · for kid") — kitchen-notes.md § Line note.
# New notes are normalised and cut to this many characters; the column stays 255.
KITCHEN_NOTE_MAX = 80


class Order(TenantAwareModel):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        IN_KITCHEN = "in_kitchen", "In kitchen"
        READY = "ready", "Ready"
        SERVED = "served", "Served"
        BILLED = "billed", "Billed"
        CANCELLED = "cancelled", "Cancelled"
        # Lines moved into another order (table-moves.md); closed like billed/cancelled.
        MERGED = "merged", "Merged"

    #: Ticket still on the floor / in the kitchen. Use these two tuples for every
    #: "is this order open/closed?" check (never a hand-written status list).
    ACTIVE_STATUSES = (Status.OPEN, Status.IN_KITCHEN, Status.READY, Status.SERVED)
    CLOSED_STATUSES = (Status.BILLED, Status.CANCELLED, Status.MERGED)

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
    # Parcel (packing-charge.md): packing charge applies to its bills when the shop has it
    # on. ``create_order`` sets it to ``table is None`` (takeaway); staff toggle it with
    # ``POST /orders/<id>/parcel/``; shifting a takeaway onto a table turns it off.
    # db_default: pre-migration code keeps inserting during a rolling deploy.
    is_parcel = models.BooleanField(default=False, db_default=False)
    # Made by the counter quick bill (quick-bill.md): the order's origin. Set once by
    # ``create_order``; never changed. (Every bill prints compact, receipt.md § Compact bill.)
    is_quick_bill = models.BooleanField(default=False, db_default=False)
    # Daily takeaway token (takeaway-tokens.md): set once by ``create_order`` on a takeaway
    # when the shop has tokens on; never changed. Kept when the order moves onto a table
    # (history), but ``token_label`` is then "". Null on dine-in / older orders.
    token_number = models.PositiveIntegerField(null=True, blank=True)
    token_business_date = models.DateField(null=True, blank=True)
    # Parcel contact (takeaway-tokens.md § Parcel contact): who to call when the parcel is
    # ready. Optional, any order; printed under the token on KOTs and the bill. Personal data:
    # never in reports, exports or audit payloads. db_default: rolling deploy.
    parcel_name = models.CharField(max_length=64, blank=True, default="", db_default="")
    parcel_phone = models.CharField(max_length=20, blank=True, default="", db_default="")
    # Set with status ``merged``: the order that received this one's lines (table-moves.md).
    merged_into = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="merged_orders",
    )
    # Who took the order (staff-sales.md): the signed-in user on ``POST /orders/``; copied
    # from the source when a table move opens a new ticket. Null = not recorded (older
    # orders). Kept when the staff member is deactivated; SET_NULL only on a hard delete.
    taken_by = models.ForeignKey(
        "core.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="orders_taken",
    )
    # Waiter rings (waiter-rings.md § 2). ``served_at``: the waiter tapped Served / Given, or
    # every sent dish was bumped to served. ``ring_quiet_until``: snoozed until then (cleared
    # by Served and by a send). ``ring_closed_at``: the waiter tapped Done; a ring due at or
    # before it never comes back. db_default null: nothing to backfill.
    served_at = models.DateTimeField(null=True, blank=True)
    ring_quiet_until = models.DateTimeField(null=True, blank=True)
    ring_closed_at = models.DateTimeField(null=True, blank=True)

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
            # GET /orders/?token=N — this branch's business day (takeaway-tokens.md).
            models.Index(
                fields=["tenant", "branch", "token_business_date", "token_number"],
                name="ord_order_t_br_token",
                condition=models.Q(token_number__isnull=False),
            ),
        ]

    def __str__(self) -> str:
        return f"{self.tenant.slug}:{self.number}"

    @property
    def is_active(self) -> bool:
        return self.status in self.ACTIVE_STATUSES

    @property
    def shows_token(self) -> bool:
        """The token is shown while the order is still takeaway (no table)."""
        return bool(self.token_number) and self.table_id is None

    @property
    def token_label(self) -> str:
        """"Token 23" while the order is takeaway and has a token, else "" (dine-in, tokens
        off when it was created, or shifted onto a table) — takeaway-tokens.md."""
        return f"Token {self.token_number}" if self.shows_token else ""


class TokenSequence(TenantAwareModel):
    """Takeaway token counter per (shop, branch, business date) — takeaway-tokens.md.

    ``last_value`` = the last token handed out that day (0 = none yet). Read only with
    ``select_for_update`` inside the order-create transaction (``orders.tokens``); the row
    is created in a savepoint, like ``fiscal.DocumentSequence``. Not a fiscal series:
    gaps (cancelled orders) are fine and the number wraps at ``Tenant.token_max``.
    """

    branch = models.ForeignKey(
        "core.Branch", on_delete=models.CASCADE, related_name="token_sequences"
    )
    business_date = models.DateField()
    last_value = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "branch", "business_date"],
                name="orders_tokenseq_tenant_branch_date_uniq",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.branch_id}:{self.business_date}→{self.last_value}"


class OrderTable(TenantAwareModel):
    """A table joined into an order by a merge (table-moves.md). The table stays occupied
    while the order is active; ``Order.table`` remains the primary table. Rows are kept
    after the order closes (history) — busy checks only look at active orders."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="table_links")
    table = models.ForeignKey(
        "tables.Table", on_delete=models.CASCADE, related_name="order_links"
    )

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["order", "table"], name="orders_ordertable_order_table_uniq"
            ),
        ]
        # "is this table busy?" — floor snapshot, occupy / release, current_order_for_table.
        indexes = [
            models.Index(fields=["tenant", "table"], name="ord_ordertable_t_table"),
        ]

    def __str__(self) -> str:
        return f"{self.order_id}:{self.table_id}"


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
    kitchen_note = models.CharField(max_length=255, blank=True, default="")  # ≤ KITCHEN_NOTE_MAX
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
    # Item adjustment (line-discounts.md): travels with the line (move, split, re-bill) and is
    # copied onto the invoice line. ``discount_amount`` is recomputed when qty or the
    # adjustment changes. db_default: pre-migration code keeps inserting during a deploy.
    discount_type = models.CharField(
        max_length=16,
        choices=LineDiscountType.choices,
        default=LineDiscountType.NONE,
        db_default=LineDiscountType.NONE.value,
    )
    discount_value = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0"), db_default=Decimal("0")
    )
    discount_reason = models.CharField(max_length=255, blank=True, default="", db_default="")
    discount_amount = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0"), db_default=Decimal("0")
    )
    # Service speed (service-speed.md § 1). ``sent_at``: when the line went to the kitchen —
    # every line of one ``send_to_kitchen`` gets the same timestamp (one "send").
    # ``ready_at``: the first time it reached ready (or served when bumped straight there);
    # a recall back to preparing clears it. Null on lines from before the release.
    sent_at = models.DateTimeField(null=True, blank=True)
    ready_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at"]
        # KDS fired lines (status preparing/ready) + void reports (status=void, updated_at window).
        indexes = [
            models.Index(fields=["tenant", "status", "updated_at"], name="ord_line_t_status_updated"),
            # Service speed report: the shop's sends in a date range (service-speed.md § 3).
            models.Index(
                fields=["tenant", "sent_at"],
                name="ord_line_t_sent",
                condition=models.Q(sent_at__isnull=False),
            ),
            # Learned normal minutes: one item's sends of the last 30 days (§ 2).
            models.Index(
                fields=["tenant", "menu_item", "sent_at"],
                name="ord_line_t_item_sent",
                condition=models.Q(sent_at__isnull=False),
            ),
        ]

    def __str__(self) -> str:
        return self.name_snapshot
