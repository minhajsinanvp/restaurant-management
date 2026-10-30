"""Admin → Orders → All orders: every order taken in the period as a card with what happened
to it (reporting.md § Orders history). Read-only.

* Scope: the shop's orders whose ``created_at`` falls in the period (business days, shop time
  zone), not ``merged``, with at least one line ever (void lines count, so a cancelled order
  shows), in ``branch`` / ``kind`` / ``taken_by``. ``meta.counts`` and ``meta.summary`` cover
  the whole scope (state ignored); the rows add the ``state`` filter and the page.
* State: one SQL expression (``_state_expression``) for the filter, the counts and the rows —
  cancelled / paid (billed) / unpaid (active with an open bill: its own ``invoice`` or a bill
  one of its lines is on) / open.
* Bills of an order = ``Order.invoice`` + every bill its lines point to (the
  ``open_orders.order_totals`` rule). Open / unpaid rows: still to collect = the bill preview
  of its unbilled non-void lines (``bill_previews``) + its open bills' amount due
  (``invoice_amount_due``), the numbers ``GET /orders/totals/`` and Open orders give.
* Kitchen: the service-speed rules (``service_speed.cooked_line_rows`` / ``kitchen_sends`` /
  ``within_normal``, normal minutes from ``orders.kitchen_times.normal_times``).

A fixed number of queries whatever the number of orders: counts (1), paid median (1), paid
total (1), cooked lines of the scope (1), the page (1) + its lines (1), its bills (1) + their
payments (1), the bill preview's shop tax rate / default branch (≤ 2), normal minutes (≤ 1).
"""
from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from django.db.models import (
    Case,
    CharField,
    Count,
    Exists,
    F,
    FloatField,
    Func,
    Max,
    Min,
    OuterRef,
    Prefetch,
    Q,
    Sum,
    Value,
    When,
)
from django.db.models.functions import Coalesce, Greatest
from rest_framework import serializers

from apps.billing.line_discounts import LineDiscountType
from apps.billing.models import Invoice, Payment
from apps.billing.services import invoice_amount_due
from apps.catalog.modifier_services import modifier_names
from apps.core.branch_services import scope_to_branch
from apps.core.models import Branch, Tenant
from apps.core.serializers import StaffRefSerializer
from apps.core.staff_attribution import filter_taken_by, parse_taken_by
from apps.orders.kitchen_times import Median, normal_times, seconds_to_minutes
from apps.orders.models import Order, OrderLine
from apps.reporting.service_speed import cooked_line_rows, kitchen_sends, within_normal
from apps.reporting.services import _range_bounds, resolve_report_period

DEFAULT_LIMIT = 60
MAX_LIMIT = 200
ITEMS_SHOWN = 6

OPEN = "open"
UNPAID = "unpaid"
PAID = "paid"
CANCELLED = "cancelled"
STATES = (OPEN, UNPAID, PAID, CANCELLED)

KIND_TABLE = "table"
KIND_TOKEN = "token"
KIND_PARCEL = "parcel"
KINDS = (KIND_TABLE, KIND_TOKEN, KIND_PARCEL)

STATE_ERROR = "state must be open, unpaid, paid or cancelled"
KIND_ERROR = "kind must be table, token or parcel"

#: Every status but ``merged``, listed positively so the ``(tenant, status, …)`` indexes apply.
_LISTED_STATUSES = (*Order.ACTIVE_STATUSES, Order.Status.BILLED, Order.Status.CANCELLED)
_SENT_STATUSES = (OrderLine.Status.PREPARING, OrderLine.Status.READY, OrderLine.Status.SERVED)

TWOPLACES = Decimal("0.01")
ZERO = Decimal("0.00")

_iso = serializers.DateTimeField().to_representation


class _EpochSeconds(Func):
    """``EXTRACT(EPOCH FROM <interval>)`` in seconds (double precision)."""

    template = "EXTRACT(EPOCH FROM (%(expressions)s))::double precision"
    output_field = FloatField()


def _money(value) -> Decimal:
    return Decimal(value or 0).quantize(TWOPLACES, rounding=ROUND_HALF_UP)


# --- params ---------------------------------------------------------------------------------


def _choice(raw: str | None, allowed: tuple, error: str) -> str | None:
    value = (raw or "").strip().lower()
    if not value:
        return None
    if value not in allowed:
        raise ValueError(error)
    return value


def parse_orders_history_filters(params, *, request) -> dict:
    """``state`` / ``kind`` / ``taken_by`` (reporting.md § Orders history) → keyword arguments
    for ``build_orders_history``. ``ValueError`` (→ 400 ``validation_error``) on a bad value."""
    return {
        "state": _choice(params.get("state"), STATES, STATE_ERROR),
        "kind": _choice(params.get("kind"), KINDS, KIND_ERROR),
        "taken_by": parse_taken_by(params.get("taken_by"), request=request),
    }


# --- scope ----------------------------------------------------------------------------------


def _state_expression(tenant: Tenant) -> Case:
    """The row's ``state`` in SQL (one rule for the filter, the counts and the rows)."""
    open_bill = Invoice.Status.OPEN
    own_open = Exists(
        Invoice.objects.for_tenant(tenant).filter(pk=OuterRef("invoice_id"), status=open_bill)
    )
    line_open = Exists(
        OrderLine.objects.for_tenant(tenant).filter(
            order_id=OuterRef("pk"), invoice__status=open_bill
        )
    )
    return Case(
        When(status=Order.Status.CANCELLED, then=Value(CANCELLED)),
        When(status=Order.Status.BILLED, then=Value(PAID)),
        When(Q(own_open) | Q(line_open), then=Value(UNPAID)),
        default=Value(OPEN),
        output_field=CharField(),
    )


def _filter_kind(qs, kind: str | None):
    if kind == KIND_TABLE:
        return qs.filter(table__isnull=False)
    if kind == KIND_TOKEN:  # ``Order.token_label`` is set: a token and still no table
        return qs.filter(token_number__isnull=False, table__isnull=True)
    if kind == KIND_PARCEL:
        return qs.filter(is_parcel=True)
    return qs


def orders_in_scope(
    tenant: Tenant,
    start: datetime,
    end: datetime,
    *,
    branch: Branch | None = None,
    kind: str | None = None,
    taken_by: UUID | str | None = None,
):
    """The period's orders (state ignored) — what ``meta.counts`` / ``meta.summary`` cover."""
    had_line = Exists(OrderLine.objects.for_tenant(tenant).filter(order_id=OuterRef("pk")))
    qs = Order.objects.for_tenant(tenant).filter(
        had_line,
        created_at__gte=start,
        created_at__lte=end,
        status__in=_LISTED_STATUSES,
    )
    qs = _filter_kind(scope_to_branch(qs, branch), kind)
    return filter_taken_by(qs, taken_by)


# --- meta -----------------------------------------------------------------------------------


def _counts(scope, state_expr) -> dict:
    """``{all, open, unpaid, paid, cancelled}`` over the scope. One grouped query."""
    grouped = scope.order_by().annotate(state=state_expr).values("state").annotate(n=Count("pk"))
    found = {row["state"]: row["n"] for row in grouped}
    counts = {state: found.get(state, 0) for state in STATES}
    return {"all": sum(counts.values()), **counts}


def _paid_minutes_median(scope) -> float | None:
    """Median ``minutes_to_paid`` of the paid orders in scope (``PERCENTILE_CONT``). One query."""
    closed = Invoice.Status.CLOSED
    row = (
        scope.filter(status=Order.Status.BILLED)
        .order_by()
        .annotate(
            first_added=Min("lines__created_at"),
            line_paid=Max("lines__invoice__closed_at", filter=Q(lines__invoice__status=closed)),
        )
        # GREATEST skips nulls: the bills its lines are on, and ``Order.invoice`` (rows billed
        # before lines carried their bill) — the service-speed table-time rule.
        .annotate(
            paid_at=Greatest(
                "line_paid", Case(When(invoice__status=closed, then=F("invoice__closed_at")))
            )
        )
        .annotate(secs=_EpochSeconds(F("paid_at") - F("first_added")))
        .aggregate(med=Median("secs"))
    )
    return seconds_to_minutes(row["med"])


def _paid_total(tenant: Tenant, scope) -> Decimal:
    """Σ total of the paid orders' non-void bills, each bill once. One query."""
    paid_ids = scope.filter(status=Order.Status.BILLED).order_by().values("pk")
    on_lines = (
        OrderLine.objects.for_tenant(tenant)
        .filter(order_id__in=paid_ids, invoice__isnull=False)
        .order_by()
        .values("invoice_id")
    )
    own = (
        scope.filter(status=Order.Status.BILLED, invoice__isnull=False)
        .order_by()
        .values("invoice_id")
    )
    total = (
        Invoice.objects.for_tenant(tenant)
        .filter(Q(pk__in=on_lines) | Q(pk__in=own))
        .exclude(status=Invoice.Status.VOID)
        .aggregate(total=Coalesce(Sum("total"), Decimal("0")))["total"]
    )
    return _money(total)


# --- rows -----------------------------------------------------------------------------------


def _load_bills(tenant: Tenant, orders: list[Order]) -> dict:
    """``{invoice_id: Invoice}`` (payments prefetched) of every bill of ``orders``. Two
    queries; none without bills."""
    ids = {o.invoice_id for o in orders if o.invoice_id}
    ids |= {ln.invoice_id for o in orders for ln in o.lines.all() if ln.invoice_id}
    if not ids:
        return {}
    rows = (
        Invoice.objects.for_tenant(tenant)
        .filter(pk__in=ids)
        .only(
            "id", "tenant_id", "number", "status", "total", "discount_amount",
            "line_discount_amount", "reprint_count", "pre_bill_printed_at", "closed_at",
            "created_at",
        )
        .prefetch_related(
            Prefetch(
                "payments", queryset=Payment.objects.only("id", "invoice_id", "method", "amount")
            )
        )
    )
    return {inv.id: inv for inv in rows}


def _payments(bills: list[Invoice]) -> list[dict]:
    per_method: dict = defaultdict(lambda: Decimal("0"))
    for bill in bills:
        for payment in bill.payments.all():
            per_method[payment.method] += payment.amount
    return [
        {"method": method, "amount": _money(amount)}
        for method, amount in sorted(per_method.items(), key=lambda kv: (-kv[1], kv[0]))
    ]


def _bill_ref(order: Order, bills: dict, line_bill_ids: set, live_count: int) -> dict | None:
    """``Order.invoice`` (the last bill made), else the newest bill its lines are on
    (a non-void one first)."""
    chosen = bills.get(order.invoice_id) if order.invoice_id else None
    if chosen is None:
        candidates = [bills[i] for i in line_bill_ids if i in bills]
        if candidates:
            chosen = max(
                candidates,
                key=lambda b: (b.status != Invoice.Status.VOID, b.created_at, str(b.id)),
            )
    if chosen is None:
        return None
    return {"id": chosen.id, "number": chosen.number, "count": live_count}


def _row(
    order: Order,
    *,
    bills: dict,
    preview: dict | None,
    sends: list[dict],
    cooked: list[tuple],
    normals: dict,
    currency_code: str,
) -> dict:
    state = order.state
    active = state in (OPEN, UNPAID)
    lines = sorted(order.lines.all(), key=lambda ln: (ln.created_at, ln.id))
    live = [ln for ln in lines if ln.status != OrderLine.Status.VOID]
    listed = lines if state == CANCELLED else live
    shown = listed[:ITEMS_SHOWN]

    line_bill_ids = {ln.invoice_id for ln in lines if ln.invoice_id}
    bill_ids = line_bill_ids | ({order.invoice_id} if order.invoice_id else set())
    own_bills = [bills[i] for i in bill_ids if i in bills]
    live_bills = [b for b in own_bills if b.status != Invoice.Status.VOID]
    open_bills = [b for b in own_bills if b.status == Invoice.Status.OPEN]
    closed_bills = [b for b in own_bills if b.status == Invoice.Status.CLOSED]

    # total / amount_due / discount
    if state == CANCELLED:
        total = sum((ln.quantity * ln.unit_price for ln in lines), Decimal("0"))
    else:
        total = sum((b.total for b in live_bills), Decimal("0"))
        if active and preview:
            total += preview["total"]
    if active:
        due = (preview["total"] if preview else ZERO) + sum(
            (invoice_amount_due(b) for b in open_bills), ZERO
        )
    else:
        due = ZERO
    discount = sum((b.discount_amount + b.line_discount_amount for b in live_bills), Decimal("0"))
    if active:
        if preview:
            discount += preview["line_discount_amount"]
    elif not live_bills:
        discount += sum(
            (ln.discount_amount for ln in listed if ln.discount_type != LineDiscountType.NC),
            Decimal("0"),
        )

    paid_at = None
    if state == PAID:
        paid_at = max((b.closed_at for b in closed_bills if b.closed_at), default=None)
    bill_printed_at = None
    if active and open_bills:
        bill_printed_at = min(b.pre_bill_printed_at or b.created_at for b in open_bills)
    minutes_to_paid = None
    if paid_at is not None and lines:
        minutes_to_paid = seconds_to_minutes((paid_at - lines[0].created_at).total_seconds())

    return {
        "id": order.id,
        "number": order.number,
        "state": state,
        "status": order.status,
        "table_label": order.table_label,
        "token_label": order.token_label,
        "is_parcel": order.is_parcel,
        "is_quick_bill": order.is_quick_bill,
        "taken_by": order.taken_by,
        "created_at": order.created_at,
        "paid_at": paid_at,
        "bill_printed_at": bill_printed_at,
        "items": [
            {
                "name": ln.name_snapshot,
                "quantity": ln.quantity,
                "modifiers": modifier_names(ln.modifiers),
            }
            for ln in shown
        ],
        "items_more": len(listed) - len(shown),
        "quantity": sum((ln.quantity for ln in listed), Decimal("0")),
        "total": _money(total),
        "amount_due": _money(due),
        "currency_code": currency_code,
        "payments": _payments(live_bills),
        "bill": _bill_ref(order, bills, line_bill_ids, len(live_bills)),
        "minutes_to_paid": minutes_to_paid,
        "kitchen_minutes": seconds_to_minutes(max((s["seconds"] for s in sends), default=None)),
        "kitchen_slow": any(
            line[2] is not None and not within_normal(line, normals) for line in cooked
        ),
        "discount": _money(discount),
        "voided_items": len(lines) - len(live),
        "reprints": sum(b.reprint_count for b in own_bills),
        "sent_to_kitchen": any(
            ln.sent_at is not None or ln.status in _SENT_STATUSES for ln in lines
        ),
    }


# --- report ---------------------------------------------------------------------------------


def build_orders_history(
    *,
    tenant: Tenant,
    day: date | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    branch: Branch | None = None,
    state: str | None = None,
    kind: str | None = None,
    taken_by: UUID | str | None = None,
    limit: int = DEFAULT_LIMIT,
    offset: int = 0,
) -> dict:
    """``{"rows": [...], "meta": {...}}`` (Decimals / datetimes; ``serialize_orders_history``
    makes the JSON). ``ValueError`` on a bad period (as ``day/``)."""
    from apps.orders.open_orders import bill_previews
    from apps.orders.selectors import with_bill_preview_relations

    tz_name = tenant.timezone or "Asia/Kolkata"
    start_day, end_day = resolve_report_period(
        tenant=tenant, day=day, date_from=date_from, date_to=date_to
    )
    start, end = _range_bounds(tenant, start_day, end_day)
    limit = max(1, min(int(limit or DEFAULT_LIMIT), MAX_LIMIT))
    offset = max(0, int(offset or 0))

    scope = orders_in_scope(tenant, start, end, branch=branch, kind=kind, taken_by=taken_by)
    state_expr = _state_expression(tenant)
    counts = _counts(scope, state_expr)
    paid_total = _paid_total(tenant, scope)
    usual_minutes_to_paid = _paid_minutes_median(scope)
    # Every cooked line of the scope's orders, whenever sent: the usual kitchen time and the
    # page rows' kitchen minutes / slow flag come from this one list.
    cooked_all = cooked_line_rows(
        OrderLine.objects.for_tenant(tenant).filter(order_id__in=scope.order_by().values("pk"))
    )
    counted_sends, _left_out = kitchen_sends(cooked_all)

    page_qs = scope.annotate(state=state_expr)
    if state:
        page_qs = page_qs.filter(state=state)
    orders = list(
        with_bill_preview_relations(page_qs).order_by("-created_at", "-id")[offset : offset + limit]
    )

    rows = []
    if orders:
        page_ids = {o.id for o in orders}
        bills = _load_bills(tenant, orders)
        previews = bill_previews(
            tenant, [o for o in orders if o.status in Order.ACTIVE_STATUSES]
        )
        cooked_by_order: dict = defaultdict(list)
        for line in cooked_all:
            if line[0] in page_ids:
                cooked_by_order[line[0]].append(line)
        sends_by_order: dict = defaultdict(list)
        for send in counted_sends:
            if send["order_id"] in page_ids:
                sends_by_order[send["order_id"]].append(send)
        normals = normal_times(
            tenant, {line[3]: line[5] for lines in cooked_by_order.values() for line in lines}
        )
        rows = [
            _row(
                order,
                bills=bills,
                preview=previews.get(order.id),
                sends=sends_by_order.get(order.id, []),
                cooked=cooked_by_order.get(order.id, []),
                normals=normals,
                currency_code=tenant.currency_code,
            )
            for order in orders
        ]

    paid_orders = counts[PAID]
    return {
        "rows": rows,
        "meta": {
            "count": counts[state] if state else counts["all"],
            "limit": limit,
            "offset": offset,
            "date_from": start_day.isoformat(),
            "date_to": end_day.isoformat(),
            "timezone": tz_name,
            "counts": counts,
            "summary": {
                "paid_total": paid_total,
                "paid_orders": paid_orders,
                "average_bill": _money(paid_total / paid_orders) if paid_orders else None,
                "usual_minutes_to_paid": usual_minutes_to_paid,
                "usual_kitchen_minutes": seconds_to_minutes(
                    statistics.median([s["seconds"] for s in counted_sends])
                    if counted_sends
                    else None
                ),
                "currency_code": tenant.currency_code,
            },
        },
    }


def _when(value: datetime | None) -> str | None:
    return _iso(value) if value is not None else None


def serialize_order_row(row: dict) -> dict:
    """``OrderHistoryRow``: money as 2-place strings, quantities as 3-place strings, minutes as
    numbers (1 decimal), datetimes ISO."""
    bill = row["bill"]
    return {
        **row,
        "id": str(row["id"]),
        "taken_by": StaffRefSerializer(row["taken_by"]).data if row["taken_by"] else None,
        "created_at": _iso(row["created_at"]),
        "paid_at": _when(row["paid_at"]),
        "bill_printed_at": _when(row["bill_printed_at"]),
        "items": [{**item, "quantity": str(item["quantity"])} for item in row["items"]],
        "quantity": str(row["quantity"]),
        "total": str(row["total"]),
        "amount_due": str(row["amount_due"]),
        "payments": [{**p, "amount": str(p["amount"])} for p in row["payments"]],
        "bill": {**bill, "id": str(bill["id"])} if bill else None,
        "discount": str(row["discount"]),
    }


def serialize_orders_history(data: dict) -> tuple[list[dict], dict]:
    """``(data, meta)`` for the envelope."""
    summary = data["meta"]["summary"]
    meta = {
        **data["meta"],
        "summary": {
            **summary,
            "paid_total": str(summary["paid_total"]),
            "average_bill": (
                str(summary["average_bill"]) if summary["average_bill"] is not None else None
            ),
        },
    }
    return [serialize_order_row(row) for row in data["rows"]], meta
