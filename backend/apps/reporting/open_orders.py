"""Admin → Open orders: the orders behind the dashboard's ``open_orders`` count
(reporting.md § Open orders list). Read-only."""
from __future__ import annotations

from decimal import Decimal

from apps.core.models import Branch, Tenant
from apps.core.serializers import StaffRefSerializer
from apps.orders.models import OrderLine
from apps.orders.open_orders import order_totals
from apps.orders.selectors import active_orders_with_items, oldest_active_orders_with_items

#: Rows returned; ``meta.count`` still counts every open order.
OPEN_ORDERS_LIST_CAP = 200


def open_orders_list(tenant: Tenant, branch: Branch | None) -> tuple[list[dict], int]:
    """(rows oldest first, count of all open orders). A fixed number of queries."""
    count = active_orders_with_items(tenant, branch=branch).count()
    orders = oldest_active_orders_with_items(tenant, branch=branch, limit=OPEN_ORDERS_LIST_CAP)
    totals = {row["order_id"]: row for row in order_totals(tenant, orders)}
    rows = []
    for order in orders:
        money = totals[order.id]
        lines = sorted(
            (ln for ln in order.lines.all() if ln.status != OrderLine.Status.VOID),
            key=lambda ln: ln.created_at,
        )
        rows.append(
            {
                "id": str(order.id),
                "number": order.number,
                "status": order.status,
                "table_label": order.table_label,
                "token_label": order.token_label,
                "is_parcel": order.is_parcel,
                "parcel_name": order.parcel_name,  # takeaway-tokens.md § Parcel contact
                "parcel_phone": order.parcel_phone,
                "taken_by": StaffRefSerializer(order.taken_by).data if order.taken_by else None,
                "created_at": order.created_at.isoformat(),
                "items": [
                    {"name": ln.name_snapshot, "quantity": str(ln.quantity), "status": ln.status}
                    for ln in lines
                ],
                "amount_due": str(
                    (money["unbilled_total"] + money["bill_due"]).quantize(Decimal("0.01"))
                ),
                "bill_printed": money["bill_printed"],
                "currency_code": money["currency_code"],
            }
        )
    return rows, count
