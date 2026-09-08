"""Receipt payload for browser print / future ESC/POS."""
from __future__ import annotations

from apps.billing.models import Invoice
from apps.core.models import Tenant
from apps.orders.models import Order


def build_receipt(*, tenant: Tenant, invoice: Invoice) -> dict:
    if invoice.tenant_id != tenant.id:
        raise ValueError("Invoice tenant mismatch")

    order = (
        Order.objects.for_tenant(tenant)
        .filter(invoice=invoice)
        .order_by("-created_at")
        .first()
    )

    lines = [
        {
            "name": line.name_snapshot,
            "quantity": line.quantity,
            "unit_price": line.unit_price,
            "line_total": line.line_total,
        }
        for line in invoice.lines.all()
    ]
    payments = [
        {
            "method": p.method,
            "amount": p.amount,
            "reference": p.reference or "",
        }
        for p in invoice.payments.all()
    ]

    return {
        "shop_name": tenant.name,
        "shop_code": tenant.slug,
        "currency_code": invoice.currency_code or tenant.currency_code or "INR",
        "invoice_number": invoice.number,
        "status": invoice.status,
        "closed_at": invoice.closed_at.isoformat() if invoice.closed_at else None,
        "table_label": order.table_label if order else "",
        "order_number": order.number if order else None,
        "lines": lines,
        "subtotal": invoice.subtotal,
        "discount_amount": invoice.discount_amount,
        "discount_reason": invoice.discount_reason or "",
        "service_charge_amount": invoice.service_charge_amount,
        "tax_amount": invoice.tax_amount,
        "total": invoice.total,
        "payments": payments,
        "footer": "Thank you — visit again",
    }
