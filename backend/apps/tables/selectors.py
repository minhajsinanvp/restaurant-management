from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from apps.core.branch_services import scope_to_branch
from apps.core.models import Branch, Tenant
from apps.tables.models import Reservation, Table
from apps.tables.services import current_order_for_table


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
    rows = []
    for table in list_tables(tenant, branch=branch):
        order = current_order_for_table(tenant, table)
        rows.append(
            {
                "table": table,
                "current_order_id": order.id if order else None,
                "current_order_number": order.number if order else None,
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
