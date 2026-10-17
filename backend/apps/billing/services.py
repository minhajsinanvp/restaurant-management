"""Billing write logic — see docs/v2/types/billing.md."""
from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from uuid import UUID
from zoneinfo import ZoneInfo

from django.db import transaction
from django.utils import timezone

from apps.billing.models import Invoice, InvoiceLine, Payment
from apps.catalog.models import MenuItem, MenuItemVariant
from apps.core.models import Branch, Tenant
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


def _compute_charge_amount(
    *,
    charge_type: str,
    charge_value: Decimal,
    base: Decimal,
    cap_at_base: bool,
) -> Decimal:
    """Percent of base, or fixed ₹. Cap fixed/percent result at base when discounting."""
    value = charge_value if charge_value >= 0 else Decimal("0")
    if charge_type == Invoice.ChargeType.NONE or value == 0:
        return Decimal("0.00")
    if charge_type == Invoice.ChargeType.PERCENT:
        if value > Decimal("100"):
            raise ValueError("Percent must be between 0 and 100")
        amount = _money(base * (value / Decimal("100")))
    elif charge_type == Invoice.ChargeType.FIXED:
        amount = _money(value)
    else:
        raise ValueError(f"Unknown charge type: {charge_type}")
    if cap_at_base and amount > base:
        amount = _money(base)
    if amount < 0:
        amount = Decimal("0.00")
    return amount


def recalculate_invoice(invoice: Invoice) -> Invoice:
    """Recompute discount/service charge, per-line GST and totals (see legal.apply_tax)."""
    from apps.billing.legal import apply_tax

    subtotal = _money(
        sum((_money(ln.quantity * ln.unit_price) for ln in invoice.lines.all()), Decimal("0"))
    )
    discount_amount = _compute_charge_amount(
        charge_type=invoice.discount_type,
        charge_value=invoice.discount_value or Decimal("0"),
        base=subtotal,
        cap_at_base=True,
    )
    after_discount = _money(subtotal - discount_amount)
    service_amount = _compute_charge_amount(
        charge_type=invoice.service_charge_type,
        charge_value=invoice.service_charge_value or Decimal("0"),
        base=after_discount,
        cap_at_base=False,
    )
    return apply_tax(
        invoice, discount_amount=discount_amount, service_charge_amount=service_amount
    )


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
) -> Invoice:
    from apps.core.branch_services import ensure_default_branch

    if client_uuid:
        existing = Invoice.objects.for_tenant(tenant).filter(client_uuid=client_uuid).first()
        if existing:
            return existing
    branch = branch or ensure_default_branch(tenant=tenant)
    # Fiscal number is assigned at close (gapless series, invoice-numbering.md);
    # an open bill carries a provisional OPEN-… reference.
    from uuid import uuid4

    from apps.fiscal.numbering import provisional_number

    invoice_id = uuid4()
    return Invoice.objects.create(
        id=invoice_id,
        tenant=tenant,
        branch=branch,
        number=provisional_number(invoice_id),
        currency_code=currency_code or tenant.currency_code,
        notes=notes,
        client_uuid=client_uuid,
        status=Invoice.Status.OPEN,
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
) -> InvoiceLine:
    """Add a line to an open bill. Direct adds (``unit_price=None``) price from the
    catalog (variant, else base). Order billing passes the order line's snapshot
    ``unit_price`` (incl. modifiers) and its ``modifiers`` — modifiers.md § Billing."""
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
            tenant=tenant, menu_item=menu_item, quantity=quantity
        )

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

    from apps.core.tax_services import resolve_tax_rate

    resolved_rate = resolve_tax_rate(
        tenant=tenant, menu_item=menu_item, tax_rate=tax_rate
    )

    subtotal, tax, total = _line_amounts(
        quantity=quantity, unit_price=unit_price, tax_rate=resolved_rate
    )
    line = InvoiceLine.objects.create(
        tenant=tenant,
        invoice=invoice,
        menu_item=menu_item,
        variant=variant,
        name_snapshot=name,
        quantity=quantity,
        unit_price=unit_price,
        tax_rate=resolved_rate,
        line_subtotal=subtotal,
        line_tax=tax,
        line_total=total,
        hsn_sac_code=menu_item.hsn_sac_code or "996331",
        # Modifiers share the item's tax rate + HSN/SAC; no separate tax line.
        modifiers=list(modifiers or []),
    )
    recalculate_invoice(invoice)
    return line


def invoice_amount_paid(invoice: Invoice) -> Decimal:
    total = sum((p.amount for p in invoice.payments.all()), Decimal("0"))
    return _money(total)


def invoice_amount_due(invoice: Invoice) -> Decimal:
    paid = invoice_amount_paid(invoice)
    due = _money(invoice.total - paid)
    return due if due > 0 else Decimal("0.00")


@transaction.atomic
def record_payment(
    *,
    tenant: Tenant,
    invoice: Invoice,
    method: str,
    amount: Decimal,
    reference: str = "",
    idempotency_key: str = "",
) -> Payment:
    """
    Lock the invoice row, then re-check status and amount due inside the lock.
    A repeated ``idempotency_key`` returns the original payment (``payment.replayed``).
    """
    from django.db import IntegrityError

    from apps.billing.locking import IdempotencyConflict, assert_open, lock_invoice

    if invoice.tenant_id != tenant.id:
        raise ValueError("Invoice tenant mismatch")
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
    allocated here from the gapless series (invoice-numbering.md).
    """
    from apps.billing.locking import assert_open, lock_invoice

    if invoice.tenant_id != tenant.id:
        raise ValueError("Invoice tenant mismatch")
    invoice = lock_invoice(tenant, invoice.pk)
    if invoice.status == Invoice.Status.CLOSED:
        invoice.already_closed = True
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
        for line in invoice.lines.select_related("menu_item"):
            deduct_for_menu_sale(
                tenant=tenant,
                menu_item=line.menu_item,
                quantity=line.quantity,
                request_id=request_id,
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

    enqueue_bill_if_enabled(tenant=tenant, invoice=invoice)
    try_finalize_order_after_invoice_close(tenant=tenant, invoice=invoice)
    return invoice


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
