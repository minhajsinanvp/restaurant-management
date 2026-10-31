"""Reports › Sales › Promoted items — docs/v2/types/promote-item.md § Report.

Plates of each promoted dish ordered while it was promoted, credited to whoever took the order
(``Order.taken_by``, like the staff report). Two queries whatever the number of promotions:
the promotions overlapping the period, then one grouped sum of their order lines (each line
belongs to at most one promotion: an item has one open promotion at a time).
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from uuid import UUID

from django.db.models import Case, CharField, Q, Sum, Value, When
from django.utils import timezone

from apps.catalog.models import MenuItemPromotion
from apps.catalog.promotion_services import promotion_windows
from apps.core.models import Branch, Tenant, User
from apps.core.serializers import StaffRefSerializer
from apps.orders.models import Order, OrderLine
from apps.reporting.services import _range_bounds, resolve_report_period

QTY = Decimal("0.001")
ZERO = Decimal("0")


def _qty(value) -> str:
    return str(Decimal(value or 0).quantize(QTY))


def _ref(user: User | None) -> dict | None:
    return StaffRefSerializer(user).data if user is not None else None


def _overlapping(tenant: Tenant, start, end):
    """Promotions on at any moment of [start, end]: started by the end, not stopped before
    the start (an open row counts until its ``ends_at``)."""
    return (
        MenuItemPromotion.objects.for_tenant(tenant)
        .filter(started_at__lte=end)
        .filter(
            Q(stopped_at__isnull=False, stopped_at__gt=start)
            | Q(stopped_at__isnull=True, ends_at__gt=start)
        )
        .select_related("menu_item", "started_by", "stopped_by")
        .order_by("-started_at")
    )


def _sold(tenant: Tenant, windows: dict, items: dict, start, end, branch: Branch | None):
    """``{(promotion_id, taken_by_id | None): quantity}`` — one grouped query."""
    whens = []
    for pid, (lo, hi, _ended, _reason) in windows.items():
        lo = max(lo, start)
        if lo >= hi:
            continue
        upper = Q(created_at__lt=hi) if hi <= end else Q(created_at__lte=end)
        whens.append(
            When(Q(menu_item_id=items[pid], created_at__gte=lo) & upper, then=Value(str(pid)))
        )
    if not whens:
        return {}
    lines = (
        OrderLine.objects.for_tenant(tenant)
        .exclude(status=OrderLine.Status.VOID)
        .exclude(order__status=Order.Status.CANCELLED)
        .filter(menu_item_id__in=set(items.values()), created_at__lte=end)
    )
    if branch is not None:
        lines = lines.filter(order__branch=branch)
    rows = (
        lines.annotate(promotion=Case(*whens, default=Value(""), output_field=CharField()))
        .exclude(promotion="")
        .order_by()
        .values("promotion", "order__taken_by")
        .annotate(qty=Sum("quantity"))
    )
    return {(UUID(r["promotion"]), r["order__taken_by"]): r["qty"] or ZERO for r in rows}


def build_promoted_report(
    *,
    tenant: Tenant,
    day: date | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    branch: Branch | None = None,
) -> dict:
    """``GET /reporting/promoted/`` — same period / branch rules as the staff report."""
    start_day, end_day = resolve_report_period(
        tenant=tenant, day=day, date_from=date_from, date_to=date_to
    )
    start, end = _range_bounds(tenant, start_day, end_day)
    now = timezone.now()
    promotions = list(_overlapping(tenant, start, end))
    windows = promotion_windows(promotions, now)
    sold = _sold(
        tenant, windows, {p.id: p.menu_item_id for p in promotions}, start, end, branch
    )

    # Tenant-scoped people: a stray id of another shop's user counts as "not recorded".
    ids = {uid for (_pid, uid) in sold if uid is not None}
    users = {u.id: u for u in User.objects.filter(tenant=tenant, pk__in=ids)}

    per_promo: dict = defaultdict(lambda: defaultdict(lambda: ZERO))
    overall: dict = defaultdict(lambda: ZERO)
    for (pid, uid), qty in sold.items():
        key = uid if uid in users else None
        per_promo[pid][key] += qty
        overall[key] += qty

    def staff_rows(acc: dict) -> list[dict]:
        rows = [(users.get(uid), qty) for uid, qty in acc.items() if qty]
        rows.sort(key=lambda r: (r[0] is None, -r[1], r[0].login_name if r[0] else ""))
        return [{"user": _ref(u), "quantity": _qty(q)} for u, q in rows]

    items = []
    for p in promotions:
        _lo, _hi, ended_at, reason = windows[p.id]
        acc = per_promo.get(p.id, {})
        items.append(
            {
                "promotion_id": str(p.id),
                "menu_item_id": str(p.menu_item_id),
                "name": p.menu_item.name,
                "started_at": p.started_at.isoformat(),
                "ended_at": ended_at.isoformat() if ended_at is not None else None,
                "end_reason": reason,
                "started_by": _ref(p.started_by),
                "stopped_by": _ref(p.stopped_by),
                "quantity": _qty(sum(acc.values(), ZERO)),
                "by_staff": staff_rows(acc),
            }
        )

    return {
        "date_from": start_day.isoformat(),
        "date_to": end_day.isoformat(),
        "timezone": tenant.timezone or "Asia/Kolkata",
        "branch": (
            {"id": str(branch.id), "code": branch.code, "name": branch.name}
            if branch is not None
            else None
        ),
        "branch_scope": "branch" if branch is not None else "all",
        "items": items,
        "by_staff": staff_rows(overall),
        "total_quantity": _qty(sum(overall.values(), ZERO)),
    }
