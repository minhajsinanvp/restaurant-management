from __future__ import annotations

from apps.core.models import Tenant
from apps.tables.models import Reservation, Table
from apps.tables.services import current_order_for_table


def list_tables(tenant: Tenant, *, active_only: bool = True):
    qs = Table.objects.for_tenant(tenant)
    if active_only:
        qs = qs.filter(is_active=True)
    return qs


def floor_snapshot(tenant: Tenant) -> list[dict]:
    rows = []
    for table in list_tables(tenant):
        order = current_order_for_table(tenant, table)
        rows.append(
            {
                "table": table,
                "current_order_id": order.id if order else None,
                "current_order_number": order.number if order else None,
            }
        )
    return rows


def list_reservations(tenant: Tenant, *, status: str | None = None):
    qs = Reservation.objects.for_tenant(tenant).select_related("table")
    if status:
        qs = qs.filter(status=status)
    return qs
