"""Read-only aggregation over billing / orders / fiscal for X and Z reports.

Cash desk never writes other apps' models. Credit notes (refunds) come from
``apps.fiscal`` when that app is installed; otherwise refunds are reported as zero.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from django.apps import apps as django_apps
from django.db.models import Count, Q, Sum
from django.db.models.functions import Coalesce

from apps.billing.line_discounts import LineDiscountType
from apps.billing.models import Invoice, InvoiceLine, Payment
from apps.core.models import Branch, Tenant
from apps.orders.models import Order, OrderLine

ZERO = Decimal("0.00")
METHODS = ("cash", "upi", "card")


def _q(value) -> Decimal:
    return Decimal(value or 0).quantize(Decimal("0.01"))


def _s(value) -> str:
    return str(_q(value))


def payments_by_method(tenant: Tenant, branch: Branch, start: datetime, end: datetime) -> dict:
    """Payments recorded in the window on this branch's bills (any non-void bill)."""
    qs = Payment.objects.for_tenant(tenant).filter(
        invoice__branch=branch, recorded_at__gte=start, recorded_at__lte=end
    ).exclude(invoice__status=Invoice.Status.VOID)
    out = {m: {"amount": ZERO, "tips": ZERO, "count": 0} for m in METHODS}
    for row in qs.values("method").annotate(
        amount=Coalesce(Sum("amount"), Decimal("0")),
        tips=Coalesce(Sum("tip_amount"), Decimal("0")),
        n=Count("id"),
    ):
        out.setdefault(row["method"], {"amount": ZERO, "tips": ZERO, "count": 0})
        out[row["method"]] = {"amount": _q(row["amount"]), "tips": _q(row["tips"]), "count": row["n"]}
    return out


def refunds_by_method(tenant: Tenant, branch: Branch, start: datetime, end: datetime) -> dict:
    """Credit-note refunds by method (``apps.fiscal``); empty when fiscal isn't installed."""
    out = {m: {"amount": ZERO, "count": 0} for m in METHODS}
    if not django_apps.is_installed("apps.fiscal"):
        return out
    try:
        CreditNote = django_apps.get_model("fiscal", "CreditNote")
    except LookupError:
        return out
    qs = CreditNote.objects.filter(
        tenant=tenant, branch=branch, issued_at__gte=start, issued_at__lte=end
    )
    for row in qs.values("refund_method").annotate(
        amount=Coalesce(Sum("total"), Decimal("0")), n=Count("id")
    ):
        method = row["refund_method"]
        if method in out:
            out[method] = {"amount": _q(row["amount"]), "count": row["n"]}
    return out


def open_bills(tenant: Tenant, branch: Branch) -> list[dict]:
    rows = Invoice.objects.for_tenant(tenant).filter(branch=branch, status=Invoice.Status.OPEN)
    return [
        {"id": str(inv.id), "number": inv.number, "total": _s(inv.total), "created_at": inv.created_at.isoformat()}
        for inv in rows.order_by("created_at")
    ]


def sales_summary(tenant: Tenant, branch: Branch, start: datetime, end: datetime) -> dict:
    closed = Invoice.objects.for_tenant(tenant).filter(
        branch=branch, status=Invoice.Status.CLOSED, closed_at__gte=start, closed_at__lte=end
    )
    agg = closed.aggregate(
        n=Count("id"),
        subtotal=Coalesce(Sum("subtotal"), Decimal("0")),
        discount=Coalesce(Sum("discount_amount"), Decimal("0")),
        item_discount=Coalesce(Sum("line_discount_amount"), Decimal("0")),
        no_charge=Coalesce(Sum("no_charge_amount"), Decimal("0")),
        service=Coalesce(Sum("service_charge_amount"), Decimal("0")),
        packing=Coalesce(Sum("packing_charge_amount"), Decimal("0")),
        tax=Coalesce(Sum("tax_amount"), Decimal("0")),
        round_off=Coalesce(Sum("round_off"), Decimal("0")),
        total=Coalesce(Sum("total"), Decimal("0")),
    )
    # line-discounts.md: a bill or item (percent / fixed) discount; complimentary is "no_charge".
    discounted = closed.filter(Q(discount_amount__gt=0) | Q(line_discount_amount__gt=0)).count()
    no_charge_lines = (
        InvoiceLine.objects.for_tenant(tenant)
        .filter(invoice__in=closed, discount_type=LineDiscountType.NC)
        .count()
    )

    tax_rows = []
    for row in (
        InvoiceLine.objects.for_tenant(tenant)
        .filter(invoice__in=closed)
        .values("tax_rate")
        .annotate(
            taxable=Coalesce(Sum("taxable_value"), Decimal("0")),
            subtotal=Coalesce(Sum("line_subtotal"), Decimal("0")),
            line_discount=Coalesce(Sum("discount_amount"), Decimal("0")),
            cgst=Coalesce(Sum("cgst_amount"), Decimal("0")),
            sgst=Coalesce(Sum("sgst_amount"), Decimal("0")),
            igst=Coalesce(Sum("igst_amount"), Decimal("0")),
            tax=Coalesce(Sum("line_tax"), Decimal("0")),
        )
        .order_by("tax_rate")
    ):
        # Legacy rows (before per-line GST) have no taxable value: fall back to the line nets
        # (an all-complimentary rate group stays 0, line-discounts.md).
        taxable = row["taxable"] if row["taxable"] else row["subtotal"] - row["line_discount"]
        tax_rows.append(
            {
                "rate": str(row["tax_rate"]),
                "taxable": _s(taxable),
                "cgst": _s(row["cgst"]),
                "sgst": _s(row["sgst"]),
                "igst": _s(row["igst"]),
                "tax": _s(row["tax"]),
            }
        )
    return {
        "bills": agg["n"],
        "subtotal": _s(agg["subtotal"]),
        "discount_total": _s(agg["discount"]),
        "discounted_bills": discounted,
        "item_discount": _s(agg["item_discount"]),
        "no_charge": _s(agg["no_charge"]),
        "no_charge_lines": no_charge_lines,
        "service_charge_total": _s(agg["service"]),
        "packing": _s(agg["packing"]),  # packing-charge.md: Σ packing on closed bills
        "tax_total": _s(agg["tax"]),
        "round_off_total": _s(agg["round_off"]),
        "net_sales": _s(agg["total"]),
        "tax_by_rate": tax_rows,
    }


def voids_summary(tenant: Tenant, branch: Branch, start: datetime, end: datetime) -> dict:
    lines = OrderLine.objects.for_tenant(tenant).filter(
        order__branch=branch,
        status=OrderLine.Status.VOID,
        updated_at__gte=start,
        updated_at__lte=end,
    )
    count = 0
    qty = Decimal("0")
    value = Decimal("0")
    for q, price in lines.values_list("quantity", "unit_price"):
        count += 1
        qty += q or 0
        value += (q or 0) * (price or 0)
    cancelled = Order.objects.for_tenant(tenant).filter(
        branch=branch, status=Order.Status.CANCELLED, updated_at__gte=start, updated_at__lte=end
    ).count()
    return {
        "lines": count,
        "quantity": str(qty.normalize()) if qty else "0",
        "value": _s(value),
        "cancelled_orders": cancelled,
    }


def open_orders_count(tenant: Tenant, branch: Branch) -> int:
    """Active orders with at least one item (an empty ticket is not an open order)."""
    from apps.orders.selectors import with_items

    return with_items(
        Order.objects.for_tenant(tenant).filter(
            branch=branch,
            status__in=[Order.Status.OPEN, Order.Status.IN_KITCHEN, Order.Status.READY, Order.Status.SERVED],
        )
    ).count()
