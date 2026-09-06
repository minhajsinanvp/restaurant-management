"""Tables write logic."""
from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from apps.core.models import Tenant
from apps.orders.models import Order
from apps.tables.models import Reservation, Table

ACTIVE_ORDER_STATUSES = (
    Order.Status.OPEN,
    Order.Status.IN_KITCHEN,
    Order.Status.READY,
    Order.Status.SERVED,
)


def create_table(
    *,
    tenant: Tenant,
    code: str,
    name: str = "",
    capacity: int = 4,
    sort_order: int = 0,
) -> Table:
    return Table.objects.create(
        tenant=tenant,
        code=code,
        name=name or code,
        capacity=capacity,
        sort_order=sort_order,
        status=Table.Status.FREE,
    )


def set_table_status(*, tenant: Tenant, table: Table, status: str) -> Table:
    if table.tenant_id != tenant.id:
        raise ValueError("Table tenant mismatch")
    if status not in Table.Status.values:
        raise ValueError("Invalid table status")
    table.status = status
    table.save(update_fields=["status", "updated_at"])
    return table


def current_order_for_table(tenant: Tenant, table: Table) -> Order | None:
    return (
        Order.objects.for_tenant(tenant)
        .filter(table=table, status__in=ACTIVE_ORDER_STATUSES)
        .order_by("-created_at")
        .first()
    )


@transaction.atomic
def occupy_table(*, tenant: Tenant, table: Table) -> Table:
    if table.tenant_id != tenant.id:
        raise ValueError("Table tenant mismatch")
    if table.status == Table.Status.BLOCKED:
        raise ValueError("Table is blocked")
    table.status = Table.Status.OCCUPIED
    table.save(update_fields=["status", "updated_at"])
    return table


@transaction.atomic
def release_table_if_idle(*, tenant: Tenant, table: Table | None) -> None:
    if table is None:
        return
    if table.tenant_id != tenant.id:
        return
    still_busy = (
        Order.objects.for_tenant(tenant)
        .filter(table=table, status__in=ACTIVE_ORDER_STATUSES)
        .exists()
    )
    if still_busy:
        return
    if table.status == Table.Status.BLOCKED:
        return
    table.status = Table.Status.FREE
    table.save(update_fields=["status", "updated_at"])


def create_reservation(
    *,
    tenant: Tenant,
    guest_name: str,
    party_size: int = 2,
    starts_at=None,
    table: Table | None = None,
    notes: str = "",
) -> Reservation:
    starts_at = starts_at or timezone.now()
    if table and table.tenant_id != tenant.id:
        raise ValueError("Table tenant mismatch")
    res = Reservation.objects.create(
        tenant=tenant,
        table=table,
        guest_name=guest_name,
        party_size=party_size,
        starts_at=starts_at,
        notes=notes or "",
        status=Reservation.Status.BOOKED,
    )
    if table and table.status == Table.Status.FREE:
        table.status = Table.Status.RESERVED
        table.save(update_fields=["status", "updated_at"])
    return res
