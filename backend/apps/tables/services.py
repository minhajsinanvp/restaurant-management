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
    code = (code or "").strip()
    if not code:
        raise ValueError("Table code required")
    existing = Table.objects.for_tenant(tenant).filter(code=code).first()
    if existing:
        if existing.is_active:
            raise ValueError("Table code already exists")
        existing.is_active = True
        existing.name = name or code
        existing.capacity = capacity
        existing.sort_order = sort_order
        existing.status = Table.Status.FREE
        existing.save(
            update_fields=[
                "is_active",
                "name",
                "capacity",
                "sort_order",
                "status",
                "updated_at",
            ]
        )
        return existing
    return Table.objects.create(
        tenant=tenant,
        code=code,
        name=name or code,
        capacity=capacity,
        sort_order=sort_order,
        status=Table.Status.FREE,
    )


def update_table(*, tenant: Tenant, table: Table, fields: dict) -> Table:
    if table.tenant_id != tenant.id:
        raise ValueError("Table tenant mismatch")
    update_fields: list[str] = ["updated_at"]
    if "code" in fields:
        code = (fields["code"] or "").strip()
        if not code:
            raise ValueError("Table code required")
        clash = (
            Table.objects.for_tenant(tenant)
            .filter(code=code, is_active=True)
            .exclude(pk=table.pk)
            .exists()
        )
        if clash:
            raise ValueError("Table code already exists")
        table.code = code
        update_fields.append("code")
    if "name" in fields:
        table.name = fields["name"] or table.code
        update_fields.append("name")
    if "capacity" in fields:
        table.capacity = fields["capacity"]
        update_fields.append("capacity")
    if "sort_order" in fields:
        table.sort_order = fields["sort_order"]
        update_fields.append("sort_order")
    if "is_active" in fields:
        table.is_active = fields["is_active"]
        update_fields.append("is_active")
    table.save(update_fields=update_fields)
    return table


def deactivate_table(*, tenant: Tenant, table: Table) -> Table:
    if table.tenant_id != tenant.id:
        raise ValueError("Table tenant mismatch")
    if current_order_for_table(tenant, table):
        raise ValueError("Cannot remove table with an open ticket — bill or cancel first")
    if table.status == Table.Status.OCCUPIED:
        raise ValueError("Cannot remove occupied table")
    table.is_active = False
    if table.status != Table.Status.BLOCKED:
        table.status = Table.Status.FREE
        table.save(update_fields=["is_active", "status", "updated_at"])
    else:
        table.save(update_fields=["is_active", "updated_at"])
    return table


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
