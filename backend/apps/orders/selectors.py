from __future__ import annotations

from uuid import UUID

from django.db.models import Exists, OuterRef, Q

from apps.core.branch_services import scope_to_branch
from apps.core.models import Branch, Tenant
from apps.orders.models import Order, OrderLine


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
        qs = qs.exclude(
            status__in=[Order.Status.BILLED, Order.Status.CANCELLED]
        )
    return qs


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
    fired = OrderLine.objects.filter(
        order_id=OuterRef("pk"),
        status__in=[OrderLine.Status.PREPARING, OrderLine.Status.READY],
    )
    qs = (
        Order.objects.for_tenant(tenant)
        .exclude(status=Order.Status.CANCELLED)
        .filter(
            Q(status__in=[Order.Status.IN_KITCHEN, Order.Status.READY]) | Q(Exists(fired))
        )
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
