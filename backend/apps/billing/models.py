"""Billing models — see docs/v2/types/billing.md."""
from __future__ import annotations

from decimal import Decimal

from django.db import models
from django.db.models.functions import Coalesce

from apps.billing.line_discounts import LineDiscountType
from apps.core.models import TenantAwareModel


class Invoice(TenantAwareModel):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        CLOSED = "closed", "Closed"
        VOID = "void", "Void"

    class ChargeType(models.TextChoices):
        NONE = "none", "None"
        PERCENT = "percent", "Percent"
        FIXED = "fixed", "Fixed"

    number = models.CharField(max_length=32)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.OPEN
    )
    branch = models.ForeignKey(
        "core.Branch",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="invoices",
    )
    client_uuid = models.UUIDField(null=True, blank=True)
    currency_code = models.CharField(max_length=3, default="INR")
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    tax_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    discount_type = models.CharField(
        max_length=16, choices=ChargeType.choices, default=ChargeType.NONE
    )
    discount_value = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    discount_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    discount_reason = models.CharField(max_length=255, blank=True, default="")
    service_charge_type = models.CharField(
        max_length=16, choices=ChargeType.choices, default=ChargeType.NONE
    )
    service_charge_value = models.DecimalField(
        max_digits=12, decimal_places=2, default=0
    )
    service_charge_amount = models.DecimalField(
        max_digits=12, decimal_places=2, default=0
    )
    # Item adjustments (line-discounts.md), recomputed with the bill: Σ line discount_amount
    # of percent/fixed lines, and of complimentary (nc) lines. ``subtotal`` stays gross.
    line_discount_amount = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0"), db_default=Decimal("0")
    )
    no_charge_amount = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0"), db_default=Decimal("0")
    )
    # Parcel packing charge (packing-charge.md): ``packing_applied`` = order.is_parcel AND
    # tenant.packing_charge_enabled when the bill is made (follows POST /orders/<id>/parcel/
    # while open); ``packing_charge_amount`` = Σ line packing_amount, inside taxable value.
    # db_default: pre-migration code keeps inserting during a rolling deploy.
    packing_applied = models.BooleanField(default=False, db_default=False)
    packing_charge_amount = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0"), db_default=Decimal("0")
    )
    # tenant.prices_include_tax when the bill is made (tax-profile.md § Tax-inclusive prices):
    # GST is backed out of the prices instead of added on top. Never changes afterwards.
    prices_include_tax = models.BooleanField(default=False, db_default=False)

    class DocumentType(models.TextChoices):
        TAX_INVOICE = "tax_invoice", "Tax invoice"
        BILL_OF_SUPPLY = "bill_of_supply", "Bill of supply"

    # --- GST document fields (billing.md / receipt.md) ---
    document_type = models.CharField(
        max_length=16, choices=DocumentType.choices, default=DocumentType.TAX_INVOICE
    )
    series = models.CharField(max_length=16, blank=True, default="")
    financial_year = models.CharField(max_length=4, blank=True, default="")  # "2627" = FY 2026-27
    round_off = models.DecimalField(max_digits=6, decimal_places=2, default=0)
    buyer_name = models.CharField(max_length=255, blank=True, default="")
    buyer_gstin = models.CharField(max_length=15, blank=True, default="")
    buyer_address = models.CharField(max_length=512, blank=True, default="")
    buyer_phone = models.CharField(max_length=32, blank=True, default="")
    place_of_supply_state = models.CharField(max_length=2, blank=True, default="")
    # Supplier legal details frozen at close (name, GSTIN, FSSAI, address, regime)
    supplier_snapshot = models.JSONField(default=dict, blank=True)
    reprint_count = models.PositiveIntegerField(default=0)
    # Latest pre-bill of this bill (quick-bill.md § Printing when a bill is paid): when it
    # was printed and the bill total it showed. Set together, only while the bill is open
    # (``services.mark_pre_bill_printed``). Close skips the tax-invoice print when the shop's
    # ``paid_bill_print`` is "skip_after_pre_bill" and ``pre_bill_total`` equals the total.
    pre_bill_printed_at = models.DateTimeField(null=True, blank=True)
    pre_bill_total = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    # Made by the counter's Print bill · pay later (quick-bill.md § Leaving an open bill): the
    # guest walked off with this bill even when the slip never printed, so leaving a ticket
    # never discards it and Discard bill needs the manager PIN, as for a printed one.
    # db_default: pre-migration code keeps inserting during a rolling deploy.
    pay_later = models.BooleanField(default=False, db_default=False)
    notes = models.TextField(blank=True, default="")
    closed_at = models.DateTimeField(null=True, blank=True)
    # Whose sale this is (staff-sales.md): the order's ``taken_by`` when billed from an
    # order (snapshot, never changed later), else the signed-in user on a direct bill.
    # Null = not recorded (older bills).
    taken_by = models.ForeignKey(
        "core.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="invoices_taken",
    )

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "number"], name="billing_invoice_tenant_number_uniq"
            ),
            models.UniqueConstraint(
                fields=["tenant", "client_uuid"],
                name="billing_invoice_tenant_client_uuid_uniq",
                condition=models.Q(client_uuid__isnull=False),
            ),
        ]
        # From real filters (Phase 2 indexes): day report / GST summary (status + closed_at
        # window), cashdesk X/Z + open bills (branch + status [+ closed_at]), bill history
        # (newest first by COALESCE(closed_at, created_at) — selectors.search_invoices).
        indexes = [
            models.Index(fields=["tenant", "status", "closed_at"], name="bill_inv_t_status_closed"),
            models.Index(
                fields=["tenant", "branch", "status", "closed_at"], name="bill_inv_t_br_status_closed"
            ),
            models.Index(
                "tenant", Coalesce("closed_at", "created_at").desc(), name="bill_inv_t_doc_at"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.tenant.slug}:{self.number}"


class InvoiceLine(TenantAwareModel):
    invoice = models.ForeignKey(
        Invoice, on_delete=models.CASCADE, related_name="lines"
    )
    menu_item = models.ForeignKey(
        "catalog.MenuItem", on_delete=models.PROTECT, related_name="invoice_lines"
    )
    variant = models.ForeignKey(
        "catalog.MenuItemVariant",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="invoice_lines",
    )
    name_snapshot = models.CharField(max_length=255)
    quantity = models.DecimalField(max_digits=12, decimal_places=3, default=1)
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    line_subtotal = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    line_tax = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    line_total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    hsn_sac_code = models.CharField(max_length=8, blank=True, default="")
    # Taxable value after this line's share of bill discount / service charge
    taxable_value = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    cgst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    sgst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    igst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    cgst_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    sgst_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    igst_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    # Modifier snapshot copied from the order line (modifiers.md); inside unit_price.
    modifiers = models.JSONField(default=list, blank=True, db_default=[])
    # Item adjustment copied from the order line (line-discounts.md); mirrored while the bill
    # is open, frozen at close. ``taxable_value`` is net of ``discount_amount``.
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
    # Packing charge (packing-charge.md): ``packing_unit_charge`` snapshots
    # MenuItem.packing_charge when the line is billed; ``packing_amount`` = qty × unit when
    # the bill applies packing and the line isn't nc (recomputed with the bill, frozen at
    # close). ``taxable_value`` includes it.
    packing_unit_charge = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0"), db_default=Decimal("0")
    )
    packing_amount = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0"), db_default=Decimal("0")
    )
    # The order line this was billed from (null: direct ``POST lines/`` or billed before
    # line-discounts). Lets an item adjustment on an open bill find its invoice line.
    order_line = models.ForeignKey(
        "orders.OrderLine",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="invoice_lines",
    )

    class Meta:
        ordering = ["created_at"]

    def __str__(self) -> str:
        return self.name_snapshot


class Payment(TenantAwareModel):
    class Method(models.TextChoices):
        CASH = "cash", "Cash"
        UPI = "upi", "UPI"
        CARD = "card", "Card"

    invoice = models.ForeignKey(
        Invoice, on_delete=models.CASCADE, related_name="payments"
    )
    method = models.CharField(max_length=16, choices=Method.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    tip_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    tendered_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    change_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    reference = models.CharField(max_length=128, blank=True, default="")
    # Client-generated key; a retried payment with the same key is not recorded twice
    idempotency_key = models.CharField(max_length=64, blank=True, default="")
    recorded_at = models.DateTimeField(auto_now_add=True)
    # Who took the money (staff-sales.md): the signed-in user recording the payment.
    # Null = not recorded (older payments). A replayed key keeps the original person.
    received_by = models.ForeignKey(
        "core.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="payments_received",
    )

    class Meta:
        ordering = ["recorded_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "idempotency_key"],
                name="billing_payment_tenant_idem_uniq",
                condition=~models.Q(idempotency_key=""),
            ),
        ]
        # Day report + cashdesk payments_by_method: tenant + recorded_at window.
        indexes = [
            models.Index(fields=["tenant", "recorded_at"], name="bill_pay_t_recorded"),
        ]

    def __str__(self) -> str:
        return f"{self.method}:{self.amount}"
