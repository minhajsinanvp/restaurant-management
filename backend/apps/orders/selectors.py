from __future__ import annotations

from uuid import UUID

from apps.core.branch_services import scope_to_branch
from apps.core.models import Branch, Tenant
from apps.orders.models import Order, OrderLine


#: ``GET /orders/`` without ``active=1`` / ``limit`` returns at most this many (newest first).
ORDERS_HISTORY_CAP = 200

#: Non-terminal statuses (``active=1``). Listed positively so ``(tenant, status, …)`` indexes apply.
ACTIVE_ORDER_STATUSES = tuple(
    s for s in Order.Status.values if s not in (Order.Status.BILLED, Order.Status.CANCELLED)
)


def list_orders(
    tenant: Tenant,
    *,
    status: str | None = None,
    no_table: bool | None = None,
    active: bool | None = None,
    branch: Branch | None = None,
):
    qs = Order.objects.for_tenant(tenant).select_related("table").prefetch_related("lines")
    qs = scope_to_branch(qs, branch)
    if status:
        qs = qs.filter(status=status)
    if no_table is True:
        qs = qs.filter(table__isnull=True)
    elif no_table is False:
        qs = qs.filter(table__isnull=False)
    if active:
        qs = qs.filter(status__in=ACTIVE_ORDER_STATUSES)
    return qs.order_by("-created_at")


def get_order(tenant: Tenant, order_id: UUID) -> Order | None:
    return (
        Order.objects.for_tenant(tenant)
        .select_related("table")
        .prefetch_related("lines")
        .filter(pk=order_id)
        .first()
    )


def kds_queue(tenant: Tenant, *, branch: Branch | None = None):
    """Kitchen tickets: every non-cancelled order that still has a fired line
    (``preparing`` / ``ready``) — **regardless of bill status**, so a pay-first café's
    ticket stays on the board after the bill closes until each line is bumped to
    ``served`` (or voided). In-kitchen/ready orders are included as before (kds.md)."""
    # Candidate ids from two index-backed lookups — (tenant, status, …) on orders and
    # (tenant, status, updated_at) on lines — instead of an EXISTS probe per historical order
    # of the shop on every KDS poll.
    fired_ids = set(
        OrderLine.objects.for_tenant(tenant)
        .filter(status__in=[OrderLine.Status.PREPARING, OrderLine.Status.READY])
        .values_list("order_id", flat=True)
    )
    live_ids = set(
        Order.objects.for_tenant(tenant)
        .filter(status__in=[Order.Status.IN_KITCHEN, Order.Status.READY])
        .values_list("id", flat=True)
    )
    qs = (
        Order.objects.for_tenant(tenant)
        .filter(pk__in=fired_ids | live_ids)
        .exclude(status=Order.Status.CANCELLED)
        .select_related("table")
        .prefetch_related("lines")
        .order_by("created_at")
    )
    return scope_to_branch(qs, branch)


def get_line(tenant: Tenant, line_id: UUID) -> OrderLine | None:
    return (
        OrderLine.objects.for_tenant(tenant)
        .select_related("order", "menu_item")
        .filter(pk=line_id)
        .first()
    )
