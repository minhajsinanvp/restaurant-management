from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db.models import Prefetch

from apps.core.branch_services import scope_to_branch
from apps.core.models import Branch, Tenant
from apps.orders.models import OrderTable
from apps.tables.models import Reservation, Table
from apps.tables.services import active_orders_on_tables, held_table_ids


def list_tables(
    tenant: Tenant,
    *,
    active_only: bool = True,
    branch: Branch | None = None,
):
    qs = Table.objects.for_tenant(tenant)
    qs = scope_to_branch(qs, branch)
    if active_only:
        qs = qs.filter(is_active=True)
    return qs


def floor_snapshot(tenant: Tenant, *, branch: Branch | None = None) -> list[dict]:
    """Tables + the newest active order on each (primary **or** linked table, table-moves.md).

    ``joined_with`` = the order's other table codes (primary first), ``is_linked`` = this
    table was joined into the order by a merge. A table with no order shows ``reserved`` only
    while a booking holds it now (reservations.md § Hold window), else ``free``. Four queries
    regardless of table count.
    """
    tables = list(list_tables(tenant, branch=branch))
    orders = (
        active_orders_on_tables(tenant, [t.id for t in tables])
        .select_related("table")
        .prefetch_related(
            Prefetch(
                "table_links",
                queryset=OrderTable.objects.select_related("table").order_by("created_at"),
            )
        )
        .order_by("created_at", "id")
    )
    by_table: dict = {}
    codes_by_order: dict = {}
    for order in orders:  # oldest first, so the newest order on a table wins
        codes = []
        if order.table_id:
            by_table[order.table_id] = order
            codes.append((order.table_id, order.table.code))
        for link in order.table_links.all():
            by_table[link.table_id] = order
            if all(tid != link.table_id for tid, _ in codes):
                codes.append((link.table_id, link.table.code))
        codes_by_order[order.id] = codes
    held = held_table_ids(tenant=tenant, table_ids=[t.id for t in tables])
    rows = []
    for table in tables:
        order = by_table.get(table.id)
        codes = codes_by_order.get(order.id, []) if order else []
        if order is None and table.status in (Table.Status.FREE, Table.Status.RESERVED):
            # The saved status only changes when something is booked, seated or released;
            # the hold window opens and closes with the clock (not saved here).
            table.status = Table.Status.RESERVED if table.id in held else Table.Status.FREE
        rows.append(
            {
                "table": table,
                "current_order_id": order.id if order else None,
                "current_order_number": order.number if order else None,
                "joined_with": [code for tid, code in codes if tid != table.id],
                "is_linked": bool(order and order.table_id != table.id),
            }
        )
    return rows


def _tenant_tz(tenant: Tenant):
    try:
        return ZoneInfo(tenant.timezone or "Asia/Kolkata")
    except Exception:
        return ZoneInfo("Asia/Kolkata")


def list_reservations(
    tenant: Tenant,
    *,
    status: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    branch: Branch | None = None,
):
    qs = Reservation.objects.for_tenant(tenant).select_related("table")
    qs = scope_to_branch(qs, branch)
    if status:
        qs = qs.filter(status=status)
    if date_from or date_to:
        tz = _tenant_tz(tenant)
        if date_from and date_to and (date_to - date_from).days > 31:
            raise ValueError("Date range max 31 days")
        if date_from:
            start = datetime.combine(date_from, time.min, tzinfo=tz)
            qs = qs.filter(starts_at__gte=start)
        if date_to:
            end = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=tz)
            qs = qs.filter(starts_at__lt=end)
    return qs
