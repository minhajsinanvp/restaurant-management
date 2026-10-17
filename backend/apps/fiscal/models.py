"""Fiscal documents: gapless number series + credit notes.

Contracts: docs/v2/types/invoice-numbering.md, docs/v2/types/credit-notes.md.
"""
from __future__ import annotations

from django.conf import settings
from django.db import models

from apps.core.models import TenantAwareModel


class DocKind(models.TextChoices):
    INVOICE = "invoice", "Tax invoice"
    BILL_OF_SUPPLY = "bill_of_supply", "Bill of supply"
    CREDIT_NOTE = "credit_note", "Credit note"


class DocumentSequence(TenantAwareModel):
    """
    One counter per (shop, document kind, series, financial year).

    ``series`` is "" for the shop-level series, or a short branch prefix when the branch
    has its own GSTIN (Rule 46: consecutive per GSTIN × FY). Rows are only ever read with
    ``select_for_update`` inside the caller's transaction, so the counter is gapless: a
    rolled-back close/credit note also rolls back the increment.
    """

    branch = models.ForeignKey(
        "core.Branch",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="document_sequences",
    )
    doc_kind = models.CharField(max_length=16, choices=DocKind.choices)
    series = models.CharField(max_length=8, blank=True, default="")
    financial_year = models.CharField(max_length=4)  # "2627" = FY 2026-27
    next_value = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "doc_kind", "series", "financial_year"],
                name="fiscal_docseq_tenant_kind_series_fy_uniq",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.doc_kind}:{self.series or '-'}:{self.financial_year}→{self.next_value}"


class CreditNote(TenantAwareModel):
    """Section 34 credit note against a closed invoice. Immutable once issued."""

    class Reason(models.TextChoices):
        RETURNED = "returned", "Goods returned"
        WRONG_ITEM = "wrong_item", "Wrong item served"
        QUALITY = "quality", "Quality complaint"
        OVERCHARGE = "overcharge", "Overcharged"
        OTHER = "other", "Other"

    class RefundMethod(models.TextChoices):
        CASH = "cash", "Cash"
        UPI = "upi", "UPI"
        CARD = "card", "Card"
        NONE = "none", "No refund (credit only)"

    class Mode(models.TextChoices):
        FULL = "full", "Full"
        LINES = "lines", "Selected lines"
        AMOUNT = "amount", "Amount"

    invoice = models.ForeignKey(
        "billing.Invoice", on_delete=models.PROTECT, related_name="credit_notes"
    )
    branch = models.ForeignKey(
        "core.Branch",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="credit_notes",
    )
    number = models.CharField(max_length=32)
    series = models.CharField(max_length=8, blank=True, default="")
    financial_year = models.CharField(max_length=4)
    mode = models.CharField(max_length=8, choices=Mode.choices)
    reason_code = models.CharField(max_length=16, choices=Reason.choices)
    reason_note = models.CharField(max_length=255, blank=True, default="")
    refund_method = models.CharField(max_length=8, choices=RefundMethod.choices)
    restock = models.BooleanField(default=False)
    currency_code = models.CharField(max_length=3, default="INR")
    taxable_total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    cgst_total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    sgst_total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    igst_total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    tax_total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    round_off = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    # Frozen copies so the printed note never changes.
    original_invoice_number = models.CharField(max_length=32)
    original_invoice_date = models.DateTimeField(null=True, blank=True)
    supplier_snapshot = models.JSONField(default=dict, blank=True)
    buyer_snapshot = models.JSONField(default=dict, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="credit_notes_created",
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="credit_notes_approved",
    )
    idempotency_key = models.CharField(max_length=64, blank=True, default="")
    reprint_count = models.PositiveIntegerField(default=0)
    issued_at = models.DateTimeField()

    class Meta:
        ordering = ["-issued_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "number"], name="fiscal_creditnote_tenant_number_uniq"
            ),
            models.UniqueConstraint(
                fields=["tenant", "idempotency_key"],
                name="fiscal_creditnote_tenant_idem_uniq",
                condition=~models.Q(idempotency_key=""),
            ),
        ]
        indexes = [
            models.Index(fields=["tenant", "-issued_at"], name="fiscal_cn_tenant_issued_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.tenant.slug}:{self.number}"


class CreditNoteLine(TenantAwareModel):
    credit_note = models.ForeignKey(
        CreditNote, on_delete=models.CASCADE, related_name="lines"
    )
    invoice_line = models.ForeignKey(
        "billing.InvoiceLine",
        on_delete=models.PROTECT,
        related_name="credit_note_lines",
    )
    name_snapshot = models.CharField(max_length=255)
    hsn_sac_code = models.CharField(max_length=8, blank=True, default="")
    # 0 for value-only lines (amount mode).
    quantity = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    unit_price = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    taxable_value = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    cgst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    sgst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    igst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    cgst_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    sgst_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    igst_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    line_total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    # Copied from the invoice line for display (modifiers.md § Billing).
    modifiers = models.JSONField(default=list, blank=True, db_default=[])

    class Meta:
        ordering = ["created_at"]

    def __str__(self) -> str:
        return self.name_snapshot
