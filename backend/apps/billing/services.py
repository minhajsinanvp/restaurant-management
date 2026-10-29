"""Billing write logic — see docs/v2/types/billing.md."""
from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from uuid import UUID
from zoneinfo import ZoneInfo

from django.db import transaction
from django.utils import timezone

from apps.billing.line_discounts import (
    HUNDRED,
    REASON_MAX,
    REASON_MIN,
    LineDiscountError,
    LineDiscountType,
    line_discount_amount,
    line_gross,
)
from apps.billing.models import Invoice, InvoiceLine, Payment
from apps.catalog.models import MenuItem, MenuItemVariant
from apps.core.models import Branch, Tenant, User
from apps.inventory.services import assert_menu_qty_available, deduct_for_menu_sale

TWOPLACES = Decimal("0.01")
# India default: FY starts 1 April (configurable later on Tenant).
FY_START_MONTH = 4


def _money(value: Decimal) -> Decimal:
    return value.quantize(TWOPLACES, rounding=ROUND_HALF_UP)


def financial_year_label(*, on: date, start_month: int = FY_START_MONTH) -> str:
    """
    Return 4-digit FY label used in invoice numbers.

    Example: 8 Sep 2026 → FY Apr 2026–Mar 2027 → \"2627\"
    """
    if on.month >= start_month:
        start_year = on.year
    else:
        start_year = on.year - 1
    end_year = start_year + 1
    return f"{start_year % 100:02d}{end_year % 100:02d}"


def _tenant_local_today(tenant: Tenant) -> date:
    try:
        tz = ZoneInfo(tenant.timezone or "Asia/Kolkata")
    except Exception:
        tz = ZoneInfo("Asia/Kolkata")
    return timezone.now().astimezone(tz).date()


def _line_amounts(
    *, quantity: Decimal, unit_price: Decimal, tax_rate: Decimal
) -> tuple[Decimal, Decimal, Decimal]:
    subtotal = _money(quantity * unit_price)
    tax = _money(subtotal * (tax_rate / Decimal("100")))
    total = _money(subtotal + tax)
    return subtotal, tax, total


def recalculate_invoice(invoice: Invoice) -> Invoice:
    """Recompute discount/service charge, per-line GST and totals and save them
    (``legal.apply_tax`` → the pure ``pricing.price_bill``).

    The bill discount is sized on Σ line nets (gross − item adjustment, line-discounts.md):
    a percent of the nets, or fixed capped at them. No item adjustments → nets == subtotal.
    """
    from apps.billing.legal import apply_tax

    return apply_tax(invoice)


@transaction.atomic
def set_invoice_pricing(
    *,
    tenant: Tenant,
    invoice: Invoice,
    discount_type: str | None = None,
    discount_value: Decimal | None = None,
    discount_reason: str | None = None,
    service_charge_type: str | None = None,
    service_charge_value: Decimal | None = None,
) -> Invoice:
    from apps.billing.locking import assert_open, lock_invoice

    if invoice.tenant_id != tenant.id:
        raise ValueError("Invoice tenant mismatch")
    # Row lock + re-check: a concurrent close must not be followed by a re-price.
    invoice = lock_invoice(tenant, invoice.pk)
    assert_open(invoice)

    update_fields: list[str] = []
    if discount_type is not None:
        if discount_type not in Invoice.ChargeType.values:
            raise ValueError("Invalid discount_type")
        invoice.discount_type = discount_type
        update_fields.append("discount_type")
        if discount_type == Invoice.ChargeType.NONE:
            invoice.discount_value = Decimal("0")
            update_fields.append("discount_value")
    if discount_value is not None and (
        discount_type is None or discount_type != Invoice.ChargeType.NONE
    ):
        if discount_value < 0:
            raise ValueError("discount_value must be ≥ 0")
        if (
            (discount_type or invoice.discount_type) == Invoice.ChargeType.PERCENT
            and discount_value > Decimal("100")
        ):
            raise ValueError("Percent must be between 0 and 100")
        invoice.discount_value = discount_value
        update_fields.append("discount_value")
    if discount_reason is not None:
        invoice.discount_reason = discount_reason.strip()[:255]
        update_fields.append("discount_reason")

    if service_charge_type is not None:
        if service_charge_type not in Invoice.ChargeType.values:
            raise ValueError("Invalid service_charge_type")
        invoice.service_charge_type = service_charge_type
        update_fields.append("service_charge_type")
        if service_charge_type == Invoice.ChargeType.NONE:
            invoice.service_charge_value = Decimal("0")
            update_fields.append("service_charge_value")
    if service_charge_value is not None and (
        service_charge_type is None
        or service_charge_type != Invoice.ChargeType.NONE
    ):
        if service_charge_value < 0:
            raise ValueError("service_charge_value must be ≥ 0")
        if (
            (service_charge_type or invoice.service_charge_type)
            == Invoice.ChargeType.PERCENT
            and service_charge_value > Decimal("100")
        ):
            raise ValueError("Percent must be between 0 and 100")
        invoice.service_charge_value = service_charge_value
        update_fields.append("service_charge_value")

    if update_fields:
        invoice.save(update_fields=[*update_fields, "updated_at"])

    invoice = recalculate_invoice(invoice)
    paid = invoice_amount_paid(invoice)
    if paid > invoice.total:
        raise ValueError(
            f"New total {invoice.total} is below amount paid {paid} — reduce payments first"
        )
    return invoice


@transaction.atomic
def create_invoice(
    *,
    tenant: Tenant,
    currency_code: str | None = None,
    notes: str = "",
    client_uuid: UUID | None = None,
    branch: Branch | None = None,
    packing_applied: bool = False,
    taken_by: User | None = None,
) -> Invoice:
    """Open bill. ``packing_applied`` (packing-charge.md) is set by order billing from
    ``order.is_parcel AND tenant.packing_charge_enabled``; a direct bill never charges it.
    ``prices_include_tax`` is copied from the shop switch (tax-profile.md). ``taken_by``
    (staff-sales.md): the order's taker, or the signed-in user on a direct bill; a
    ``client_uuid`` replay returns the existing bill unchanged."""
    from apps.core.branch_services import ensure_default_branch
    from apps.core.staff_attribution import staff_for_tenant

    taken_by = staff_for_tenant(tenant, taken_by)
    if client_uuid:
        existing = Invoice.objects.for_tenant(tenant).filter(client_uuid=client_uuid).first()
        if existing:
            return existing
    # Fiscal number is assigned at close (gapless series, invoice-numbering.md);
    # an open bill carries a provisional OPEN-… reference.
    from apps.fiscal.numbering import provisional_number

    invoice = new_invoice(
        tenant=tenant,
        branch=branch or ensure_default_branch(tenant=tenant),
        currency_code=currency_code,
        notes=notes,
        client_uuid=client_uuid,
        packing_applied=packing_applied,
        taken_by=taken_by,
    )
    invoice.number = provisional_number(invoice.id)
    invoice.save(force_insert=True)
    return invoice


def new_invoice(
    *,
    tenant: Tenant,
    branch: Branch | None,
    currency_code: str | None = None,
    notes: str = "",
    client_uuid: UUID | None = None,
    packing_applied: bool = False,
    taken_by: User | None = None,
) -> Invoice:
    """The open bill ``create_invoice`` saves — unsaved, no number, no DB access. The
    open-orders bill preview prices this same object (quick-bill.md § Open orders screen),
    so whatever a new bill starts with (currency, packing, tax-inclusive prices, the
    discount / service-charge defaults of the model) is decided here once."""
    return Invoice(
        tenant=tenant,
        branch=branch,
        currency_code=currency_code or tenant.currency_code,
        notes=notes,
        client_uuid=client_uuid,
        status=Invoice.Status.OPEN,
        packing_applied=bool(packing_applied),
        prices_include_tax=bool(tenant.prices_include_tax),
        taken_by=taken_by,
    )


def new_invoice_line(
    *,
    tenant: Tenant,
    invoice: Invoice,
    menu_item: MenuItem,
    tax_rate: Decimal,
    quantity: Decimal = Decimal("1"),
    variant: MenuItemVariant | None = None,
    unit_price: Decimal | None = None,
    modifiers: list | None = None,
    discount_type: str = "none",
    discount_value: Decimal | None = None,
    discount_reason: str = "",
    order_line_id=None,
) -> InvoiceLine:
    """The line ``add_invoice_line`` saves — unsaved, ``tax_rate`` already resolved
    (``core.tax_services.resolve_tax_rate``), no DB access. Also what the open-orders bill
    preview prices. Raises ``ValueError`` on a negative price or an unknown adjustment."""
    if variant:
        catalog_price = variant.price
        name = f"{menu_item.name} ({variant.name})"
    else:
        catalog_price = menu_item.base_price
        name = menu_item.name
    if unit_price is None:
        unit_price = catalog_price
    unit_price = _money(Decimal(unit_price))
    if unit_price < 0:
        raise ValueError("unit_price must be ≥ 0")
    subtotal, tax, total = _line_amounts(
        quantity=quantity, unit_price=unit_price, tax_rate=tax_rate
    )
    if discount_type not in LineDiscountType.values:
        raise ValueError("Invalid discount_type")
    if discount_type == LineDiscountType.NONE:
        discount_value, discount_reason = Decimal("0"), ""
    discount_value = Decimal(discount_value or 0)
    return InvoiceLine(
        tenant=tenant,
        invoice=invoice,
        menu_item=menu_item,
        variant=variant,
        name_snapshot=name,
        quantity=quantity,
        unit_price=unit_price,
        tax_rate=tax_rate,
        line_subtotal=subtotal,
        line_tax=tax,
        line_total=total,
        hsn_sac_code=menu_item.hsn_sac_code or "996331",
        # Modifiers share the item's tax rate + HSN/SAC; no separate tax line.
        modifiers=list(modifiers or []),
        discount_type=discount_type,
        discount_value=discount_value,
        discount_reason=(discount_reason or "")[:255],
        discount_amount=line_discount_amount(discount_type, discount_value, subtotal),
        order_line_id=order_line_id,
        # packing-charge.md: snapshot the item's per-unit charge; the bill decides whether it
        # applies (``packing_applied``) and recalculation sets ``packing_amount``.
        packing_unit_charge=_money(Decimal(menu_item.packing_charge or 0)),
    )


@transaction.atomic
def add_invoice_line(
    *,
    tenant: Tenant,
    invoice: Invoice,
    menu_item: MenuItem,
    quantity: Decimal = Decimal("1"),
    tax_rate: Decimal | None = None,
    variant: MenuItemVariant | None = None,
    skip_stock_check: bool = False,
    unit_price: Decimal | None = None,
    modifiers: list | None = None,
    discount_type: str = "none",
    discount_value: Decimal | None = None,
    discount_reason: str = "",
    order_line_id=None,
) -> InvoiceLine:
    """Add a line to an open bill. Direct adds (``unit_price=None``) price from the
    catalog (variant, else base). Order billing passes the order line's snapshot
    ``unit_price`` (incl. modifiers), its ``modifiers``, its item adjustment
    (``discount_*``, line-discounts.md) and ``order_line_id`` — modifiers.md § Billing."""
    from apps.billing.locking import assert_open, lock_invoice

    if invoice.tenant_id != tenant.id:
        raise ValueError("Invoice tenant mismatch")
    # Row lock + re-check: a line must never land on a bill closed concurrently.
    invoice = lock_invoice(tenant, invoice.pk)
    assert_open(invoice)
    if menu_item.tenant_id != tenant.id:
        raise ValueError("Menu item tenant mismatch")
    if variant and variant.item_id != menu_item.id:
        raise ValueError("Variant does not belong to menu item")

    if not skip_stock_check:
        assert_menu_qty_available(
            tenant=tenant, menu_item=menu_item, quantity=quantity, variant=variant
        )

    from apps.core.tax_services import resolve_tax_rate

    line = new_invoice_line(
        tenant=tenant,
        invoice=invoice,
        menu_item=menu_item,
        tax_rate=resolve_tax_rate(tenant=tenant, menu_item=menu_item, tax_rate=tax_rate),
        quantity=quantity,
        variant=variant,
        unit_price=unit_price,
        modifiers=modifiers,
        discount_type=discount_type,
        discount_value=discount_value,
        discount_reason=discount_reason,
        order_line_id=order_line_id,
    )
    line.save(force_insert=True)
    recalculate_invoice(invoice)
    return line


class LegacyInvoiceLine(ValueError):
    """Open bill made before line-discounts: the order line has no invoice line link."""


def _find_invoice_line_for_order_line(*, tenant: Tenant, invoice: Invoice, order_line) -> InvoiceLine:
    """The (locked) invoice line billed from ``order_line``. Bills made before this slice
    carry no ``order_line`` link: link it when exactly one unlinked line matches the order
    line's item, variant, qty, price and modifiers, else refuse (discard and re-bill)."""
    qs = InvoiceLine.objects.for_tenant(tenant).select_for_update().filter(invoice=invoice)
    line = qs.filter(order_line_id=order_line.id).first()
    if line is not None:
        return line
    candidates = [
        ln
        for ln in qs.filter(
            order_line__isnull=True,
            menu_item_id=order_line.menu_item_id,
            variant_id=order_line.variant_id,
            quantity=order_line.quantity,
            unit_price=order_line.unit_price,
        )
        if list(ln.modifiers or []) == list(order_line.modifiers or [])
    ]
    if len(candidates) != 1:
        raise LegacyInvoiceLine(
            "This bill was made before item discounts. Discard the bill and bill again to "
            "discount this item."
        )
    line = candidates[0]
    line.order_line_id = order_line.id
    return line


def apply_order_line_discount_to_invoice(
    *, tenant: Tenant, invoice: Invoice, order_line
) -> Invoice:
    """Mirror ``order_line``'s item adjustment onto its line on the OPEN ``invoice`` and
    re-price the bill (line-discounts.md). The caller holds the invoice row lock (taken
    before the order / line locks) inside its transaction. Raises ``ValueError`` when the
    new total would fall below what was already paid."""
    from apps.billing.locking import assert_open

    if invoice.tenant_id != tenant.id or order_line.tenant_id != tenant.id:
        raise ValueError("Invoice tenant mismatch")
    assert_open(invoice)
    inv_line = _find_invoice_line_for_order_line(
        tenant=tenant, invoice=invoice, order_line=order_line
    )
    inv_line.discount_type = order_line.discount_type
    inv_line.discount_value = order_line.discount_value
    inv_line.discount_reason = order_line.discount_reason
    inv_line.discount_amount = line_discount_amount(
        inv_line.discount_type,
        inv_line.discount_value,
        line_gross(inv_line.quantity, inv_line.unit_price),
    )
    inv_line.save(
        update_fields=[
            "discount_type",
            "discount_value",
            "discount_reason",
            "discount_amount",
            "order_line",
            "updated_at",
        ]
    )
    invoice = recalculate_invoice(invoice)
    paid = invoice_amount_paid(invoice)
    if paid > invoice.total:
        raise ValueError(
            f"New total {invoice.total} would be below the {paid} already paid. "
            "Remove payments first."
        )
    return invoice


def set_invoice_packing(*, tenant: Tenant, invoice: Invoice, applied: bool) -> Invoice:
    """Turn the packing charge on/off on an OPEN bill and re-price it (packing-charge.md,
    ``POST /orders/<id>/parcel/``). The caller holds the invoice row lock (taken before the
    order lock) inside its transaction. Raises ``ValueError`` when the new total would fall
    below what was already paid; ``InvoiceNotOpen`` on a closed / void bill."""
    from apps.billing.locking import assert_open

    if invoice.tenant_id != tenant.id:
        raise ValueError("Invoice tenant mismatch")
    assert_open(invoice)
    applied = bool(applied)
    if invoice.packing_applied != applied:
        invoice.packing_applied = applied
        invoice.save(update_fields=["packing_applied", "updated_at"])
    invoice = recalculate_invoice(invoice)
    paid = invoice_amount_paid(invoice)
    if paid > invoice.total:
        raise ValueError(
            f"New total {invoice.total} would be below the {paid} already paid. "
            "Remove payments first."
        )
    return invoice


@transaction.atomic
def set_invoice_no_charge(*, tenant: Tenant, invoice: Invoice, reason: str) -> tuple[Invoice, dict]:
    """Whole bill on the house (line-discounts.md): every line → ``nc`` (same reason, also on
    their order lines), bill discount + service charge cleared, total 0. Open bills with no
    payments only. Returns ``(invoice, summary)`` for the audit row; approval is checked by
    the caller inside the same transaction."""
    from apps.billing.locking import assert_open, lock_invoice

    if invoice.tenant_id != tenant.id:
        raise ValueError("Invoice tenant mismatch")
    reason = (reason or "").strip() if isinstance(reason, str) else ""
    if len(reason) < REASON_MIN:
        raise LineDiscountError("Give a reason (at least 3 characters).", "reason")
    reason = reason[:REASON_MAX]
    # Lock order: invoice → its lines → their order lines (close / discard lock the invoice first).
    invoice = lock_invoice(tenant, invoice.pk)
    assert_open(invoice)
    if invoice_amount_paid(invoice) > 0:
        raise ValueError(
            "This bill already has payments. Remove payments first — a no-charge bill takes no payment."
        )
    lines = list(
        InvoiceLine.objects.for_tenant(tenant)
        .select_for_update()
        .filter(invoice=invoice)
        .order_by("created_at", "id")
    )
    if not lines:
        raise ValueError("Add items to the bill first.")
    gross = Decimal("0.00")
    summary_lines = []
    now = timezone.now()  # bulk_update skips auto_now
    for ln in lines:
        ln.updated_at = now
        amount = line_gross(ln.quantity, ln.unit_price)
        gross += amount
        ln.discount_type = LineDiscountType.NC
        ln.discount_value = HUNDRED
        ln.discount_reason = reason
        ln.discount_amount = amount
        summary_lines.append(
            {"name": ln.name_snapshot, "quantity": str(ln.quantity.normalize()), "amount": str(amount)}
        )
    InvoiceLine.objects.bulk_update(
        lines, ["discount_type", "discount_value", "discount_reason", "discount_amount", "updated_at"]
    )
    invoice.discount_type = Invoice.ChargeType.NONE
    invoice.discount_value = Decimal("0")
    invoice.discount_reason = ""
    invoice.service_charge_type = Invoice.ChargeType.NONE
    invoice.service_charge_value = Decimal("0")
    invoice.save(
        update_fields=[
            "discount_type",
            "discount_value",
            "discount_reason",
            "service_charge_type",
            "service_charge_value",
            "updated_at",
        ]
    )
    from apps.orders.services import apply_no_charge_to_order_lines

    apply_no_charge_to_order_lines(tenant=tenant, invoice_id=invoice.id, reason=reason)
    invoice = recalculate_invoice(invoice)
    return invoice, {"lines": summary_lines, "gross": str(_money(gross)), "reason": reason}


def invoice_amount_paid(invoice: Invoice) -> Decimal:
    total = sum((p.amount for p in invoice.payments.all()), Decimal("0"))
    return _money(total)


def invoice_amount_due(invoice: Invoice) -> Decimal:
    paid = invoice_amount_paid(invoice)
    due = _money(invoice.total - paid)
    return due if due > 0 else Decimal("0.00")


def split_payment_amounts(due: Decimal, parts: list[dict]) -> list[tuple[str, Decimal, str]]:
    """Split pay (quick-bill.md § Discount and split pay): ``(method, amount, reference)`` per
    part. Every part but the last keeps its amount; the last takes what is left of ``due``.
    ``ValueError`` when the first parts already cover the bill (nothing left for the last)."""
    fixed = [_money(p["amount"]) for p in parts[:-1]]
    rest = _money(due - sum(fixed, Decimal("0")))
    if rest <= 0:
        raise ValueError("The first part already covers the bill — pay with one method.")
    amounts = [*fixed, rest]
    return [(p["method"], amt, p.get("reference") or "") for p, amt in zip(parts, amounts)]


@transaction.atomic
def record_payment(
    *,
    tenant: Tenant,
    invoice: Invoice,
    method: str,
    amount: Decimal,
    reference: str = "",
    idempotency_key: str = "",
    received_by: User | None = None,
) -> Payment:
    """
    Lock the invoice row, then re-check status and amount due inside the lock.
    A repeated ``idempotency_key`` returns the original payment (``payment.replayed``),
    keeping its original ``received_by`` (staff-sales.md).
    """
    from django.db import IntegrityError

    from apps.billing.locking import IdempotencyConflict, assert_open, lock_invoice
    from apps.core.staff_attribution import staff_for_tenant

    if invoice.tenant_id != tenant.id:
        raise ValueError("Invoice tenant mismatch")
    received_by = staff_for_tenant(tenant, received_by)
    key = (idempotency_key or "").strip()[:64]
    invoice = lock_invoice(tenant, invoice.pk)
    if key:
        existing = Payment.objects.for_tenant(tenant).filter(idempotency_key=key).first()
        if existing is not None:
            if existing.invoice_id != invoice.id:
                raise IdempotencyConflict(
                    "This payment key was already used for another bill."
                )
            existing.replayed = True
            return existing
    assert_open(invoice)
    if amount <= 0:
        raise ValueError("Payment amount must be positive")
    invoice = recalculate_invoice(invoice)
    due = invoice_amount_due(invoice)
    amount = _money(amount)
    if amount > due:
        raise ValueError(
            f"Payment {amount} exceeds amount due {due}"
        )
    try:
        with transaction.atomic():
            payment = Payment.objects.create(
                tenant=tenant,
                invoice=invoice,
                method=method,
                amount=amount,
                reference=reference or "",
                idempotency_key=key,
                received_by=received_by,
            )
    except IntegrityError:
        if not key:
            raise
        payment = Payment.objects.for_tenant(tenant).get(idempotency_key=key)
        if payment.invoice_id != invoice.id:
            raise IdempotencyConflict("This payment key was already used for another bill.")
        payment.replayed = True
        return payment
    payment.replayed = False
    return payment


@transaction.atomic
def close_invoice(
    *,
    tenant: Tenant,
    invoice: Invoice,
    request_id: str = "",
    deduct_stock: bool = True,
) -> Invoice:
    """
    Lock the invoice row; re-check inside the lock so stock is deducted exactly once.
    Closing an already-closed bill is a no-op (``invoice.already_closed``) so offline
    replays are safe; a VOID bill raises ``InvoiceNotOpen``. The fiscal number is
    allocated here from the gapless series (invoice-numbering.md). The BILL print follows
    the shop's ``paid_bill_print`` (``invoice.bill_print_skipped``, ``skip_bill_print_at_close``).
    """
    from apps.billing.locking import assert_open, lock_invoice

    if invoice.tenant_id != tenant.id:
        raise ValueError("Invoice tenant mismatch")
    invoice = lock_invoice(tenant, invoice.pk)
    if invoice.status == Invoice.Status.CLOSED:
        invoice.already_closed = True
        invoice.bill_print_skipped = False  # nothing printed or skipped by this call
        return invoice
    assert_open(invoice)
    invoice.already_closed = False

    invoice = recalculate_invoice(invoice)
    if not invoice.lines.exists():
        raise ValueError("Cannot close empty invoice")

    due = invoice_amount_due(invoice)
    if due > 0:
        raise ValueError(
            f"Cannot close — amount due {due} (record payments first)"
        )

    if deduct_stock:
        for line in invoice.lines.select_related("menu_item", "variant"):
            deduct_for_menu_sale(
                tenant=tenant,
                menu_item=line.menu_item,
                quantity=line.quantity,
                request_id=request_id,
                variant=line.variant,  # size share of the recipe (inventory.md)
            )

    from apps.billing.legal import freeze_at_close

    freeze_at_close(invoice)  # supplier snapshot + place of supply + HSN/SAC
    from apps.fiscal.numbering import assign_invoice_number

    # Provisional → next number; legacy pre-numbered bills are kept only if they fit the
    # closing FY/series, else re-numbered (invoice-numbering.md § Legacy).
    number_fields = assign_invoice_number(
        tenant=tenant, invoice=invoice, request_id=request_id
    )
    invoice.status = Invoice.Status.CLOSED
    invoice.closed_at = timezone.now()
    invoice.save(update_fields=["status", "closed_at", *number_fields, "updated_at"])
    from apps.printjobs.services import enqueue_bill_if_enabled
    from apps.orders.services import try_finalize_order_after_invoice_close

    # quick-bill.md § Printing when a bill is paid: the shop may not want a slip now. The
    # ORIGINAL stays unissued (``…/print/`` or the receipt page's Print issues it later).
    invoice.bill_print_skipped = bool(
        getattr(tenant, "print_bill_on_close", True)
        and skip_bill_print_at_close(tenant=tenant, invoice=invoice)
    )
    if not invoice.bill_print_skipped:
        enqueue_bill_if_enabled(tenant=tenant, invoice=invoice)
    try_finalize_order_after_invoice_close(tenant=tenant, invoice=invoice)
    return invoice


def skip_bill_print_at_close(*, tenant: Tenant, invoice: Invoice) -> bool:
    """True when closing ``invoice`` should not print it, per the shop's ``paid_bill_print``
    (quick-bill.md § Printing when a bill is paid): "on_request" never prints at close;
    "skip_after_pre_bill" skips when the bill's latest pre-bill showed the same total as the
    bill has now; "always" prints."""
    mode = getattr(tenant, "paid_bill_print", Tenant.PaidBillPrint.ALWAYS)
    if mode == Tenant.PaidBillPrint.ON_REQUEST:
        return True
    if mode == Tenant.PaidBillPrint.SKIP_AFTER_PRE_BILL:
        return invoice.pre_bill_total is not None and invoice.pre_bill_total == invoice.total
    return False


def mark_pre_bill_printed(
    *, tenant: Tenant, invoice: Invoice, total: Decimal | None = None
) -> bool:
    """Record a pre-bill of an OPEN bill (quick-bill.md § Printing when a bill is paid):
    ``pre_bill_printed_at`` = now and ``pre_bill_total`` = the total the slip showed
    (``total``, else ``invoice.total`` as loaded); the latest pre-bill wins. One targeted
    UPDATE scoped to the shop and to ``status = open``, so a closed or void bill is never
    touched. Returns whether a row was marked; ``invoice`` gets the new values when it was.

    Browser pre-bills mark at once; a print-app pre-bill marks only when the app says it
    printed (``printjobs.services.ack_print_job``)."""
    if invoice.tenant_id != tenant.id:
        raise ValueError("Invoice tenant mismatch")
    shown = invoice.total if total is None else total
    now = timezone.now()
    marked = (
        Invoice.objects.for_tenant(tenant)
        .filter(pk=invoice.pk, status=Invoice.Status.OPEN)
        .update(pre_bill_printed_at=now, pre_bill_total=shown, updated_at=now)
    )
    if marked:
        invoice.pre_bill_printed_at = now
        invoice.pre_bill_total = shown
    return bool(marked)


@transaction.atomic
def discard_open_invoice(*, tenant: Tenant, invoice: Invoice) -> Invoice:
    """
    Void an unpaid open invoice and release order lines back to unbilled.
    Used when staff leaves floor before pay — can re-select seats/items.
    The bill never received a fiscal number (assigned at close), so no gap is created.
    """
    from apps.billing.locking import assert_open, lock_invoice

    if invoice.tenant_id != tenant.id:
        raise ValueError("Invoice tenant mismatch")
    invoice = lock_invoice(tenant, invoice.pk)
    assert_open(invoice)
    if invoice_amount_paid(invoice) > 0:
        raise ValueError(
            "Invoice has payments — cannot discard; close or refund first"
        )

    from apps.orders.models import Order, OrderLine

    OrderLine.objects.for_tenant(tenant).filter(invoice=invoice).update(invoice=None)
    Order.objects.for_tenant(tenant).filter(invoice=invoice).update(invoice=None)

    invoice.status = Invoice.Status.VOID
    invoice.notes = (invoice.notes or "").strip()
    suffix = "Discarded unpaid (re-bill)"
    invoice.notes = f"{invoice.notes}\n{suffix}".strip() if invoice.notes else suffix
    invoice.save(update_fields=["status", "notes", "updated_at"])
    return invoice
