"""Receipt payload for browser print / future ESC/POS."""
from __future__ import annotations

from apps.billing.models import Invoice
from apps.core.models import Tenant
from apps.core.tax_services import invoice_tax_display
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
    if order is None:
        # Split-bill: invoice linked via OrderLine, not always Order.invoice
        from apps.orders.models import OrderLine

        line = (
            OrderLine.objects.for_tenant(tenant)
            .filter(invoice=invoice)
            .select_related("order")
            .first()
        )
        order = line.order if line else None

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

    tax_disp = invoice_tax_display(tenant=tenant, invoice=invoice)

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
        "taxable_value": tax_disp["taxable_value"],
        "tax_amount": invoice.tax_amount,
        "gst_total": tax_disp["gst_total"],
        "gst_rate_percent": tax_disp["gst_rate_percent"],
        "tax_split_halves": tax_disp["tax_split_halves"],
        "cgst_rate_percent": tax_disp["cgst_rate_percent"],
        "sgst_rate_percent": tax_disp["sgst_rate_percent"],
        "cgst_amount": tax_disp["cgst_amount"],
        "sgst_amount": tax_disp["sgst_amount"],
        "total": invoice.total,
        "payments": payments,
        "footer": "Thank you — visit again",
    }
