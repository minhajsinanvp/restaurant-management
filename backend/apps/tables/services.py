"""Tables write logic."""
from __future__ import annotations

from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from apps.core.models import Branch, Tenant
from apps.orders.models import Order
from apps.tables.models import Reservation, Table

ACTIVE_ORDER_STATUSES = (
    Order.Status.OPEN,
    Order.Status.IN_KITCHEN,
    Order.Status.READY,
    Order.Status.SERVED,
)

# Common restaurant practice (OpenTable / NRA-style defaults).
HOLD_BEFORE_MINUTES = 15
HOLD_AFTER_MINUTES = 15


def create_table(
    *,
    tenant: Tenant,
    code: str,
    name: str = "",
    capacity: int = 4,
    sort_order: int = 0,
    branch: Branch | None = None,
) -> Table:
    from apps.core.branch_services import ensure_default_branch

    branch = branch or ensure_default_branch(tenant=tenant)
    code = (code or "").strip()
    if not code:
        raise ValueError("Table code required")
    existing = (
        Table.objects.for_tenant(tenant).filter(branch=branch, code=code).first()
    )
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
        branch=branch,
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
            .filter(branch=table.branch, code=code, is_active=True)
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
    assert_table_openable_for_walk_in(tenant=tenant, table=table)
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
    # Keep reserved if a booked hold still active
    hold = active_booked_hold(tenant=tenant, table=table)
    if hold:
        table.status = Table.Status.RESERVED
        table.save(update_fields=["status", "updated_at"])
        return
    table.status = Table.Status.FREE
    table.save(update_fields=["status", "updated_at"])


def reservation_hold_bounds(starts_at):
    """Early arrive window and late grace end."""
    hold_from = starts_at - timedelta(minutes=HOLD_BEFORE_MINUTES)
    hold_until = starts_at + timedelta(minutes=HOLD_AFTER_MINUTES)
    return hold_from, hold_until


def active_booked_hold(
    *, tenant: Tenant, table: Table, now=None
) -> Reservation | None:
    """
    Booked reservation that still owns the table (until late grace ends).
    """
    now = now or timezone.now()
    qs = (
        Reservation.objects.for_tenant(tenant)
        .filter(table=table, status=Reservation.Status.BOOKED)
        .order_by("starts_at")
    )
    for res in qs:
        _from, until = reservation_hold_bounds(res.starts_at)
        # Hold from booking: block walk-ins until grace ends
        if now <= until:
            return res
    return None


def assert_table_openable_for_walk_in(*, tenant: Tenant, table: Table) -> None:
    hold = active_booked_hold(tenant=tenant, table=table)
    if hold is None:
        return
    _from, until = reservation_hold_bounds(hold.starts_at)
    raise ValueError(
        f"Table reserved for {hold.guest_name} "
        f"(hold until {until.astimezone().strftime('%H:%M')}). "
        f"Mark Seated in Reservations first, or wait past {HOLD_AFTER_MINUTES} min grace."
    )


def capacity_warning(*, table: Table | None, party_size: int) -> bool:
    """True when party exceeds seats — soft warn only, never blocks book."""
    if table is None:
        return False
    return party_size > table.capacity


def create_reservation(
    *,
    tenant: Tenant,
    guest_name: str,
    party_size: int = 2,
    starts_at=None,
    table: Table | None = None,
    notes: str = "",
    branch: Branch | None = None,
) -> Reservation:
    from apps.core.branch_services import ensure_default_branch

    starts_at = starts_at or timezone.now()
    if table and table.tenant_id != tenant.id:
        raise ValueError("Table tenant mismatch")
    if table and table.status == Table.Status.BLOCKED:
        raise ValueError("Table is blocked")
    if table and table.status == Table.Status.OCCUPIED:
        raise ValueError("Table is occupied — pick another or leave unassigned")
    name = (guest_name or "").strip()
    if not name:
        raise ValueError("Guest name required")
    if party_size < 1:
        raise ValueError("party_size must be ≥ 1")
    branch = branch or (table.branch if table else None) or ensure_default_branch(
        tenant=tenant
    )
    # Soft capacity: party_size may exceed table.capacity (host judgment)
    res = Reservation.objects.create(
        tenant=tenant,
        branch=branch,
        table=table,
        guest_name=name[:128],
        party_size=party_size,
        starts_at=starts_at,
        notes=(notes or "").strip()[:255],
        status=Reservation.Status.BOOKED,
    )
    if table and table.status == Table.Status.FREE:
        table.status = Table.Status.RESERVED
        table.save(update_fields=["status", "updated_at"])
    return res


def _release_table_if_only_booking(*, tenant: Tenant, table: Table | None) -> None:
    if table is None:
        return
    if table.status not in (Table.Status.RESERVED, Table.Status.FREE):
        return
    still = active_booked_hold(tenant=tenant, table=table)
    if still:
        if table.status != Table.Status.RESERVED:
            table.status = Table.Status.RESERVED
            table.save(update_fields=["status", "updated_at"])
        return
    if table.status == Table.Status.RESERVED:
        table.status = Table.Status.FREE
        table.save(update_fields=["status", "updated_at"])


@transaction.atomic
def set_reservation_status(
    *,
    tenant: Tenant,
    reservation: Reservation,
    status: str,
) -> Reservation:
    if reservation.tenant_id != tenant.id:
        raise ValueError("Reservation tenant mismatch")
    if reservation.status != Reservation.Status.BOOKED:
        raise ValueError("Only booked reservations can change status")
    allowed = {
        Reservation.Status.SEATED,
        Reservation.Status.CANCELLED,
        Reservation.Status.NO_SHOW,
    }
    if status not in allowed:
        raise ValueError("Status must be seated, cancelled, or no_show")

    reservation.status = status
    reservation.save(update_fields=["status", "updated_at"])

    # Seated / cancel / no_show: drop this booking's hold so POS can open (or free)
    _release_table_if_only_booking(tenant=tenant, table=reservation.table)
    return reservation
