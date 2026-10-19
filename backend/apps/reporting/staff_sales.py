"""Staff sales report + "my day" — docs/v2/types/staff-sales.md.

Sales belong to whoever took the order (``Order.taken_by`` → ``Invoice.taken_by``); money
belongs to whoever recorded the payment (``Payment.received_by``). Every number is one
aggregate query grouped by the FK (no per-person queries), over exactly the rows the day
report reads, so the totals reconcile with ``build_day_report`` for the same period/branch.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from django.db.models import Count, Q, Sum
from django.db.models.functions import Coalesce

from apps.billing.models import Invoice, Payment
from apps.core.branch_services import scope_to_branch
from apps.core.models import Branch, Tenant, User
from apps.core.serializers import StaffRefSerializer
from apps.orders.models import Order
from apps.reporting.services import _range_bounds, resolve_report_period

TWOPLACES = Decimal("0.01")
METHODS = ("cash", "upi", "card")
ZERO = Decimal("0")
_MONEY_KEYS = ("sales_total", "avg_bill", "tips", "collected_total")


def _money(value) -> Decimal:
    return Decimal(value or 0).quantize(TWOPLACES, rounding=ROUND_HALF_UP)


def _blank() -> dict:
    return {
        "orders": 0,
        "cancelled_orders": 0,
        "bills": 0,
        "sales_total": ZERO,
        "tips": ZERO,
        "collected": {m: ZERO for m in METHODS},
    }


def _has_activity(row: dict) -> bool:
    return bool(
        row["orders"]
        or row["cancelled_orders"]
        or row["bills"]
        or row["sales_total"]
        or row["tips"]
        or any(row["collected"].values())
    )


def _aggregate(
    *, tenant: Tenant, start, end, branch: Branch | None, user: User | None = None
) -> dict[UUID | None, dict]:
    """``{user_id | None: counters}`` for the window. ``user`` narrows every query to that
    person (my day). Four grouped queries, whatever the number of staff."""
    acc: dict[UUID | None, dict] = defaultdict(_blank)
    closed_out = (Order.Status.MERGED, Order.Status.CANCELLED)

    orders = scope_to_branch(
        Order.objects.for_tenant(tenant).filter(created_at__gte=start, created_at__lte=end),
        branch,
    )
    if user is not None:
        orders = orders.filter(taken_by=user)
    for row in (
        orders.order_by()
        .values("taken_by")
        .annotate(
            n=Count("id", filter=~Q(status__in=closed_out)),
            cancelled=Count("id", filter=Q(status=Order.Status.CANCELLED)),
        )
    ):
        acc[row["taken_by"]]["orders"] += row["n"]
        acc[row["taken_by"]]["cancelled_orders"] += row["cancelled"]

    # Same rows as the day report's closed_invoices / sales_total (Invoice.branch).
    closed = scope_to_branch(
        Invoice.objects.for_tenant(tenant).filter(
            status=Invoice.Status.CLOSED, closed_at__gte=start, closed_at__lte=end
        ),
        branch,
    )
    if user is not None:
        closed = closed.filter(taken_by=user)
    for row in (
        closed.order_by()
        .values("taken_by")
        .annotate(n=Count("id"), sales=Coalesce(Sum("total"), ZERO))
    ):
        acc[row["taken_by"]]["bills"] += row["n"]
        acc[row["taken_by"]]["sales_total"] += row["sales"]

    # Same rows as the day report's payments_by_method / tips_total (invoice closed,
    # recorded in range, Invoice.branch).
    payments = Payment.objects.for_tenant(tenant).filter(
        invoice__status=Invoice.Status.CLOSED,
        recorded_at__gte=start,
        recorded_at__lte=end,
    )
    if branch is not None:
        payments = payments.filter(invoice__branch=branch)

    tips = payments if user is None else payments.filter(invoice__taken_by=user)
    for row in (
        tips.order_by()
        .values("invoice__taken_by")
        .annotate(tips=Coalesce(Sum("tip_amount"), ZERO))
    ):
        acc[row["invoice__taken_by"]]["tips"] += row["tips"]

    money = payments if user is None else payments.filter(received_by=user)
    for row in (
        money.order_by()
        .values("received_by", "method")
        .annotate(total=Coalesce(Sum("amount"), ZERO))
    ):
        if row["method"] in METHODS:
            acc[row["received_by"]]["collected"][row["method"]] += row["total"]

    return acc


def _finish(counters: dict, user_ref: dict | None) -> dict:
    collected = {m: _money(counters["collected"][m]) for m in METHODS}
    sales = _money(counters["sales_total"])
    bills = counters["bills"]
    return {
        "user": user_ref,
        "orders": counters["orders"],
        "cancelled_orders": counters["cancelled_orders"],
        "bills": bills,
        "sales_total": sales,
        "avg_bill": _money(sales / bills) if bills else _money(ZERO),
        "tips": _money(counters["tips"]),
        "collected": collected,
        "collected_total": _money(sum(collected.values(), ZERO)),
    }


def _user_ref(user: User) -> dict:
    return {**StaffRefSerializer(user).data, "is_active": bool(user.is_active)}


def _merge(into: dict, other: dict) -> None:
    for key in ("orders", "cancelled_orders", "bills", "sales_total", "tips"):
        into[key] += other[key]
    for m in METHODS:
        into["collected"][m] += other["collected"][m]


def build_staff_rows(
    *, tenant: Tenant, start, end, branch: Branch | None
) -> tuple[list[dict], dict]:
    """(rows, totals). One row per person with activity, then the "not recorded" row
    (``user`` null) when there is unattributed activity."""
    acc = _aggregate(tenant=tenant, start=start, end=end, branch=branch)
    ids = [uid for uid in acc if uid is not None]
    # Tenant-scoped: a stray id of another shop's user can never be shown — it is
    # counted as "not recorded" instead (keeps the totals reconciled).
    users = {u.id: u for u in User.objects.filter(tenant=tenant, pk__in=ids)}

    unrecorded = _blank()
    rows: list[dict] = []
    for uid, counters in acc.items():
        user = users.get(uid) if uid is not None else None
        if user is None:
            _merge(unrecorded, counters)
            continue
        if _has_activity(counters):
            rows.append(_finish(counters, _user_ref(user)))
    rows.sort(key=lambda r: (-r["sales_total"], r["user"]["username"]))
    if _has_activity(unrecorded):
        rows.append(_finish(unrecorded, None))

    total = _blank()
    for counters in acc.values():
        _merge(total, counters)
    finished = _finish(total, None)
    totals = {k: v for k, v in finished.items() if k not in ("user", "avg_bill")}
    return rows, totals


def build_staff_report(
    *,
    tenant: Tenant,
    day: date | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    branch: Branch | None = None,
) -> dict:
    """``GET /reporting/staff/`` — same period / branch rules as the day report."""
    start_day, end_day = resolve_report_period(
        tenant=tenant, day=day, date_from=date_from, date_to=date_to
    )
    start, end = _range_bounds(tenant, start_day, end_day)
    rows, totals = build_staff_rows(tenant=tenant, start=start, end=end, branch=branch)
    return {
        "date_from": start_day.isoformat(),
        "date_to": end_day.isoformat(),
        "timezone": tenant.timezone or "Asia/Kolkata",
        "currency_code": tenant.currency_code or "INR",
        "branch": (
            {"id": str(branch.id), "code": branch.code, "name": branch.name}
            if branch is not None
            else None
        ),
        "branch_scope": "branch" if branch is not None else "all",
        "rows": rows,
        "totals": totals,
    }


def build_my_day(*, tenant: Tenant, user: User) -> dict:
    """``GET /reporting/staff/me/`` — today (tenant TZ), all branches, the caller's row."""
    if user.tenant_id != tenant.id:
        raise ValueError("Staff tenant mismatch")
    today, _ = resolve_report_period(tenant=tenant)
    start, end = _range_bounds(tenant, today, today)
    acc = _aggregate(tenant=tenant, start=start, end=end, branch=None, user=user)
    return {
        "date": today.isoformat(),
        "currency_code": tenant.currency_code or "INR",
        "row": _finish(acc.get(user.id) or _blank(), _user_ref(user)),
    }


# --- JSON (money as 2-decimal strings, like the day report) --------------------------


def serialize_row(row: dict) -> dict:
    out = dict(row)
    for key in _MONEY_KEYS:
        if key in out:
            out[key] = str(out[key])
    out["collected"] = {m: str(v) for m, v in row["collected"].items()}
    return out


def serialize_staff_report(data: dict) -> dict:
    return {
        **data,
        "rows": [serialize_row(r) for r in data["rows"]],
        "totals": serialize_row(data["totals"]),
    }


def serialize_my_day(data: dict) -> dict:
    return {**data, "row": serialize_row(data["row"])}
