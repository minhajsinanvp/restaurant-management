"""Billing write logic — see docs/v2/types/billing.md."""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from uuid import UUID

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from apps.catalog.models import MenuItem, MenuItemVariant
from apps.core.models import Tenant
from apps.inventory.services import assert_menu_qty_available, deduct_for_menu_sale
from apps.billing.models import Invoice, InvoiceLine, Payment

TWOPLACES = Decimal("0.01")


def _money(value: Decimal) -> Decimal:
    return value.quantize(TWOPLACES, rounding=ROUND_HALF_UP)


def _next_invoice_number(tenant: Tenant) -> str:
    # Simple sequence INV-0001 — FY series later
    agg = Invoice.objects.for_tenant(tenant).aggregate(n=Max("number"))
    last = agg["n"]
    seq = 1
    if last and last.startswith("INV-"):
        try:
            seq = int(last.split("-", 1)[1]) + 1
        except ValueError:
            seq = Invoice.objects.for_tenant(tenant).count() + 1
    else:
        seq = Invoice.objects.for_tenant(tenant).count() + 1
    return f"INV-{seq:04d}"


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
    if amount <= 0:
        raise ValueError("Payment amount must be positive")
    return Payment.objects.create(
        tenant=tenant,
        invoice=invoice,
        method=method,
        amount=_money(amount),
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
    return invoice
