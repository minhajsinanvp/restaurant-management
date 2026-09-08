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
from apps.core.models import Tenant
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


def _next_invoice_number(tenant: Tenant) -> str:
    """
    Allocate next number for current financial year: ``2627-0001``.

    Sequence resets each FY. Must run inside ``transaction.atomic``.
    """
    today = _tenant_local_today(tenant)
    fy = financial_year_label(on=today)
    prefix = f"{fy}-"
    last = (
        Invoice.objects.for_tenant(tenant)
        .select_for_update()
        .filter(number__startswith=prefix)
        .order_by("-created_at")
        .values_list("number", flat=True)
        .first()
    )
    seq = 1
    if last and last.startswith(prefix):
        try:
            seq = int(last[len(prefix) :]) + 1
        except ValueError:
            seq = 1
    # Prefer lexical-safe padding; widen if shop exceeds 9999 in one FY.
    width = 4 if seq < 10000 else len(str(seq))
    return f"{prefix}{seq:0{width}d}"


def _line_amounts(
    *, quantity: Decimal, unit_price: Decimal, tax_rate: Decimal
) -> tuple[Decimal, Decimal, Decimal]:
    subtotal = _money(quantity * unit_price)
    tax = _money(subtotal * (tax_rate / Decimal("100")))
    total = _money(subtotal + tax)
    return subtotal, tax, total


def recalculate_invoice(invoice: Invoice) -> Invoice:
    lines = list(invoice.lines.all())
    subtotal = sum((ln.line_subtotal for ln in lines), Decimal("0"))
    tax = sum((ln.line_tax for ln in lines), Decimal("0"))
    invoice.subtotal = _money(subtotal)
    invoice.tax_amount = _money(tax)
    invoice.total = _money(subtotal + tax)
    invoice.save(update_fields=["subtotal", "tax_amount", "total", "updated_at"])
    return invoice


@transaction.atomic
def create_invoice(
    *,
    tenant: Tenant,
    currency_code: str | None = None,
    notes: str = "",
    client_uuid: UUID | None = None,
) -> Invoice:
    if client_uuid:
        existing = Invoice.objects.for_tenant(tenant).filter(client_uuid=client_uuid).first()
        if existing:
            return existing
    return Invoice.objects.create(
        tenant=tenant,
        number=_next_invoice_number(tenant),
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
    tax_rate: Decimal = Decimal("5.00"),
    variant: MenuItemVariant | None = None,
    skip_stock_check: bool = False,
) -> InvoiceLine:
    if invoice.tenant_id != tenant.id:
        raise ValueError("Invoice tenant mismatch")
    if invoice.status != Invoice.Status.OPEN:
        raise ValueError("Invoice is not open")
    if menu_item.tenant_id != tenant.id:
        raise ValueError("Menu item tenant mismatch")
    if variant and variant.item_id != menu_item.id:
        raise ValueError("Variant does not belong to menu item")

    if not skip_stock_check:
        assert_menu_qty_available(
            tenant=tenant, menu_item=menu_item, quantity=quantity
        )

    if variant:
        unit_price = variant.price
        name = f"{menu_item.name} ({variant.name})"
    else:
        unit_price = menu_item.base_price
        name = menu_item.name

    subtotal, tax, total = _line_amounts(
        quantity=quantity, unit_price=unit_price, tax_rate=tax_rate
    )
    line = InvoiceLine.objects.create(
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
) -> Payment:
    if invoice.tenant_id != tenant.id:
        raise ValueError("Invoice tenant mismatch")
    if invoice.status != Invoice.Status.OPEN:
        raise ValueError("Invoice is not open")
    if amount <= 0:
        raise ValueError("Payment amount must be positive")
    invoice = recalculate_invoice(invoice)
    due = invoice_amount_due(invoice)
    amount = _money(amount)
    if amount > due:
        raise ValueError(
            f"Payment {amount} exceeds amount due {due}"
        )
    return Payment.objects.create(
        tenant=tenant,
        invoice=invoice,
        method=method,
        amount=amount,
        reference=reference or "",
    )


@transaction.atomic
def close_invoice(
    *,
    tenant: Tenant,
    invoice: Invoice,
    request_id: str = "",
    deduct_stock: bool = True,
) -> Invoice:
    if invoice.tenant_id != tenant.id:
        raise ValueError("Invoice tenant mismatch")
    if invoice.status != Invoice.Status.OPEN:
        raise ValueError("Invoice is not open")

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

    invoice.status = Invoice.Status.CLOSED
    invoice.closed_at = timezone.now()
    invoice.save(update_fields=["status", "closed_at", "updated_at"])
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
    """
    if invoice.tenant_id != tenant.id:
        raise ValueError("Invoice tenant mismatch")
    if invoice.status != Invoice.Status.OPEN:
        raise ValueError("Only an open invoice can be discarded")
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
