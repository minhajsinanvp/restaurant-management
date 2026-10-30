from __future__ import annotations

from uuid import UUID

from django.db.models import Exists, OuterRef, Prefetch

from apps.core.branch_services import scope_to_branch
from apps.core.models import Branch, Tenant
from apps.orders.models import Order, OrderLine, OrderTable


#: ``GET /orders/`` without ``active=1`` / ``limit`` returns at most this many (newest first).
ORDERS_HISTORY_CAP = 200

#: Non-terminal statuses (``active=1``; excludes billed / cancelled / merged). Listed
#: positively so ``(tenant, status, …)`` indexes apply.
ACTIVE_ORDER_STATUSES = Order.ACTIVE_STATUSES


def with_order_relations(qs, *, lines=None):
    """Everything ``OrderSerializer`` reads, without N+1: table, merged-into number,
    who took it (staff-sales.md), lines and linked tables (table-moves.md). ``lines``: a
    line queryset to prefetch instead of the plain one (e.g. with their menu items)."""
    return qs.select_related("table", "merged_into", "taken_by").prefetch_related(
        Prefetch("lines", queryset=lines) if lines is not None else "lines",
        Prefetch(
            "table_links",
            queryset=OrderTable.objects.select_related("table").order_by("created_at"),
        ),
    )


def with_items(qs):
    """Only orders with at least one item (a non-void line). An order with nothing on it is
    not an open order: not on Open orders, the day close or the dashboard (quick-bill.md
    § Leaving an empty bill; the ticket removes it on the way out)."""
    live = OrderLine.objects.filter(order_id=OuterRef("pk")).exclude(status=OrderLine.Status.VOID)
    return qs.filter(Exists(live))


def active_orders_with_items(tenant: Tenant, *, branch: Branch | None = None):
    """The dashboard's "Open orders" (reporting.md ``open_orders``): active orders with at
    least one item in ``branch`` (``None`` = every branch). One queryset for the count and
    Admin → Open orders (``GET /reporting/open-orders/``), so the two always agree."""
    qs = Order.objects.for_tenant(tenant).filter(status__in=ACTIVE_ORDER_STATUSES)
    return with_items(scope_to_branch(qs, branch))


def oldest_active_orders_with_items(
    tenant: Tenant, *, branch: Branch | None = None, limit: int
) -> list[Order]:
    """Admin → Open orders: ``active_orders_with_items``, oldest first, at most ``limit``,
    loaded for ``open_orders.order_totals`` (lines with menu item, tax profile and variant;
    branch; taker) in two queries."""
    qs = with_bill_preview_relations(active_orders_with_items(tenant, branch=branch))
    return list(qs.order_by("created_at")[:limit])


#: ``GET /orders/open/`` returns at most this many orders (quick-bill.md § Open orders screen).
OPEN_ORDERS_CAP = 100


def open_orders_without_bill(tenant: Tenant, *, branch: Branch | None = None) -> list[Order]:
    """Open orders of ``branch`` (the request branch; ``None`` = every branch) with **no
    bill yet**: status active (not billed / cancelled / merged), no ``Order.invoice`` and no
    non-void line on a bill — the rule of web ``lib/pos/openTickets.ts``
    ``openTicketsWithoutBill`` (a printed bill waiting for payment is in Unpaid bills, a
    split-billed order is part billed) and at least one item (``with_items``). Newest first, at most ``OPEN_ORDERS_CAP``.

    Loaded for ``OrderSerializer`` and the bill preview (lines with menu item, tax profile and
    variant; the order's branch) in a fixed number of queries (quick-bill.md § Open orders
    screen)."""
    billed_line = (
        OrderLine.objects.for_tenant(tenant)
        .filter(order_id=OuterRef("pk"), invoice__isnull=False)
        .exclude(status=OrderLine.Status.VOID)
    )
    lines = OrderLine.objects.select_related("menu_item__tax_profile", "variant")
    qs = (
        with_order_relations(Order.objects.for_tenant(tenant), lines=lines)
        .select_related("branch")
        .filter(status__in=ACTIVE_ORDER_STATUSES, invoice__isnull=True)
        .filter(~Exists(billed_line))
    )
    qs = with_items(qs)
    return list(scope_to_branch(qs, branch).order_by("-created_at")[:OPEN_ORDERS_CAP])


def with_bill_preview_relations(qs):
    """What ``open_orders.bill_previews`` reads and nothing more: the order's branch and taker
    (bill header), its lines with menu item, tax profile and variant (bill lines). Also loads
    Admin → All orders' page (``reporting.orders_history``)."""
    return qs.select_related("branch", "taken_by").prefetch_related(
        Prefetch(
            "lines",
            queryset=OrderLine.objects.select_related("menu_item__tax_profile", "variant"),
        )
    )


def order_for_bill_preview(tenant: Tenant, order_id: UUID) -> Order | None:
    """``GET /orders/<id>/bill-preview/`` (quick-bill.md § Bill preview and table totals):
    this shop's order, any branch and status (like ``get_order``), loaded for
    ``bill_previews`` in two queries."""
    return (
        with_bill_preview_relations(Order.objects.for_tenant(tenant))
        .filter(pk=order_id)
        .first()
    )


def active_orders_for_totals(tenant: Tenant, *, branch: Branch | None = None) -> list[Order]:
    """``GET /orders/totals/``: the active orders of ``branch`` (the request branch; ``None`` =
    every branch) — the set of ``GET /orders/?active=1`` — newest first, at most
    ``OPEN_ORDERS_CAP``, loaded for ``bill_previews`` (lines carry their ``invoice_id`` for the
    open-bill lookup) in two queries."""
    qs = with_bill_preview_relations(Order.objects.for_tenant(tenant)).filter(
        status__in=ACTIVE_ORDER_STATUSES
    )
    return list(scope_to_branch(qs, branch).order_by("-created_at")[:OPEN_ORDERS_CAP])


def list_orders(
    tenant: Tenant,
    *,
    status: str | None = None,
    no_table: bool | None = None,
    active: bool | None = None,
    branch: Branch | None = None,
    token: int | None = None,
    taken_by: UUID | str | None = None,
):
    """``token``: that token on the current business date (takeaway-tokens.md), active
    orders only, in ``branch`` (the request branch). An order shifted onto a table keeps
    its number, so it is still found (its ``token_label`` is ""). ``taken_by``: a parsed
    ``?taken_by=`` (``staff_attribution.parse_taken_by``; staff-sales.md)."""
    from apps.core.staff_attribution import filter_taken_by

    qs = with_order_relations(Order.objects.for_tenant(tenant))
    qs = scope_to_branch(qs, branch)
    qs = filter_taken_by(qs, taken_by)
    if status:
        qs = qs.filter(status=status)
    if no_table is True:
        qs = qs.filter(table__isnull=True)
    elif no_table is False:
        qs = qs.filter(table__isnull=False)
    if active or token is not None:
        qs = qs.filter(status__in=ACTIVE_ORDER_STATUSES)
    if token is not None:
        from apps.orders.tokens import token_business_date

        qs = qs.filter(token_number=token, token_business_date=token_business_date(tenant))
    return qs.order_by("-created_at")


def get_order(tenant: Tenant, order_id: UUID) -> Order | None:
    return with_order_relations(Order.objects.for_tenant(tenant)).filter(pk=order_id).first()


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
        with_order_relations(Order.objects.for_tenant(tenant))
        .filter(pk__in=fired_ids | live_ids)
        # merged orders hold only void lines; their lines show on the target ticket
        .exclude(status__in=[Order.Status.CANCELLED, Order.Status.MERGED])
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
