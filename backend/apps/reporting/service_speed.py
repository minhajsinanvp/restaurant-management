"""Service speed report — docs/v2/types/service-speed.md § 3.

**Table time**: one row per dine-in visit = an order on a table, billed (not cancelled /
merged), whose last closed bill closed in the period. Start = the earliest ``sent_at`` of its
lines (older orders / no kitchen: the first line's ``created_at``); end = that last bill's
``closed_at``. Visits under 5 minutes or over 4 hours are left out. Joined tables are one
order (merged orders are status ``merged``); a moved table keeps its order.

**Kitchen time**: one row per send = the lines of one order with the same ``sent_at`` in the
period. Only cooked lines count (not void, the item's cooking time on); a send without one is
not a kitchen send at all. Send minutes = the latest ``ready_at`` of its cooked lines −
``sent_at``; a cooked line never Ready, or a time under 30 s / over 90 min → ``left_out``.

Fixed number of queries whatever the counts: table visits (2: the visits, the bills of the
longest 5), compare visits (1), kitchen lines (1), compare kitchen lines (1), normal minutes
(1), the KDS module check (1). Medians / buckets / hours are worked out in Python.
"""
from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from django.db.models import Case, F, Max, Min, Q, When
from django.db.models.functions import Greatest
from rest_framework import serializers

from apps.billing.models import Invoice
from apps.core.branch_services import scope_to_branch
from apps.core.models import Branch, Tenant
from apps.orders.kitchen_times import (
    LATE_GRACE_MINUTES,
    MAX_SECONDS,
    MIN_SECONDS,
    normal_times,
    round_minutes,
)
from apps.orders.models import Order, OrderLine
from apps.reporting.services import _range_bounds, resolve_report_period

TABLE_MIN_SECONDS = 5 * 60
TABLE_MAX_SECONDS = 4 * 60 * 60
LONGEST_LIMIT = 5
SLOW_ITEMS_LIMIT = 10
SLOW_ITEMS_MIN_LINES = 3
KDS_MODULE = "orders.kds"

TWOPLACES = Decimal("0.01")
ONEPLACE = Decimal("0.1")

_iso = serializers.DateTimeField().to_representation


def _median_minutes(seconds: list[float]) -> float | None:
    if not seconds:
        return None
    return round_minutes(Decimal(str(statistics.median(seconds))) / 60)


def _percent(part: int, whole: int) -> float | None:
    if not whole:
        return None
    return float((Decimal(part) * 100 / Decimal(whole)).quantize(ONEPLACE, rounding=ROUND_HALF_UP))


def _compare_days(start_day: date, end_day: date) -> tuple[date, date]:
    """The same number of days right before ``start_day`` (as DayReport.compare)."""
    span = (end_day - start_day).days + 1
    prev_to = start_day - timedelta(days=1)
    return prev_to - timedelta(days=span - 1), prev_to


# --- table time -----------------------------------------------------------------------------


def _table_visits(
    tenant: Tenant, start: datetime, end: datetime, branch: Branch | None
) -> list[dict]:
    """Dine-in visits whose last closed bill closed in [start, end], with start / end /
    seconds; left-out visits flagged. One query."""
    closed = Invoice.Status.CLOSED
    # WHERE prefilter (index on bills' closed_at): an order whose LAST bill closed in the
    # range has at least one bill closed in it. The HAVING below still picks the last one.
    billed_in_range = (
        OrderLine.objects.for_tenant(tenant)
        .filter(invoice__status=closed, invoice__closed_at__gte=start, invoice__closed_at__lte=end)
        .order_by()
        .values("order_id")
    )
    qs = scope_to_branch(
        Order.objects.for_tenant(tenant).filter(
            Q(pk__in=billed_in_range)
            | Q(invoice__status=closed, invoice__closed_at__gte=start, invoice__closed_at__lte=end),
            status=Order.Status.BILLED,
            table__isnull=False,
        ),
        branch,
    )
    rows = (
        qs.order_by()
        .annotate(
            first_sent=Min("lines__sent_at"),
            first_added=Min("lines__created_at"),
            line_paid=Max("lines__invoice__closed_at", filter=Q(lines__invoice__status=closed)),
        )
        .annotate(
            # Bills hold the order's lines; ``Order.invoice`` (the last bill made) is a
            # fallback for rows billed before lines carried their bill. GREATEST skips nulls.
            paid_at=Greatest(
                "line_paid",
                Case(When(invoice__status=closed, then=F("invoice__closed_at"))),
            )
        )
        .filter(paid_at__gte=start, paid_at__lte=end)
        .values(
            "id", "number", "table_label", "first_sent", "first_added", "paid_at",
            "taken_by__login_name",
        )
    )
    visits = []
    for row in rows:
        started = row["first_sent"] or row["first_added"]
        if started is None:
            continue  # an order with no line at all cannot be billed; defensive
        seconds = (row["paid_at"] - started).total_seconds()
        visits.append(
            {
                **row,
                "started_at": started,
                "seconds": seconds,
                "counted": TABLE_MIN_SECONDS <= seconds <= TABLE_MAX_SECONDS,
            }
        )
    return visits


def _bill_totals(tenant: Tenant, order_ids: list) -> dict:
    """``{order_id: Σ total of its closed bills}`` (each bill once). One query."""
    if not order_ids:
        return {}
    pairs = (
        OrderLine.objects.for_tenant(tenant)
        .filter(order_id__in=order_ids, invoice__status=Invoice.Status.CLOSED)
        .order_by()
        .values_list("order_id", "invoice_id", "invoice__total")
        .distinct()
    )
    totals: dict = defaultdict(lambda: Decimal("0"))
    for order_id, _invoice_id, total in pairs:
        totals[order_id] += total or Decimal("0")
    return totals


def _table_part(
    tenant: Tenant, start: datetime, end: datetime, branch: Branch | None, tz: ZoneInfo,
    compare_visits: list[dict],
) -> dict:
    visits = _table_visits(tenant, start, end, branch)
    counted = [v for v in visits if v["counted"]]
    seconds = [v["seconds"] for v in counted]

    buckets = {"under_30": 0, "m30_60": 0, "m60_90": 0, "over_90": 0}
    hours: dict[int, list[float]] = defaultdict(list)
    for v in counted:
        minutes = v["seconds"] / 60
        if minutes < 30:
            buckets["under_30"] += 1
        elif minutes < 60:
            buckets["m30_60"] += 1
        elif minutes < 90:
            buckets["m60_90"] += 1
        else:
            buckets["over_90"] += 1
        hours[v["started_at"].astimezone(tz).hour].append(v["seconds"])

    longest = sorted(counted, key=lambda v: (-v["seconds"], v["paid_at"], v["number"]))[
        :LONGEST_LIMIT
    ]
    totals = _bill_totals(tenant, [v["id"] for v in longest])
    return {
        "tables": len(counted),
        "left_out": len(visits) - len(counted),
        "usual_minutes": _median_minutes(seconds),
        "compare_usual_minutes": _median_minutes(
            [v["seconds"] for v in compare_visits if v["counted"]]
        ),
        "buckets": buckets,
        "by_hour": [
            {
                "hour": hour,
                "tables": len(hours.get(hour, [])),
                "usual_minutes": _median_minutes(hours.get(hour, [])),
            }
            for hour in range(24)
        ],
        "longest": [
            {
                "order_id": str(v["id"]),
                "order_number": v["number"],
                "table_label": v["table_label"],
                "started_at": _iso(v["started_at"]),
                "paid_at": _iso(v["paid_at"]),
                "minutes": round_minutes(Decimal(str(v["seconds"])) / 60),
                "bill_total": totals.get(v["id"], Decimal("0")).quantize(
                    TWOPLACES, rounding=ROUND_HALF_UP
                ),
                "waiter": v["taken_by__login_name"],
            }
            for v in longest
        ],
    }


# --- kitchen time ---------------------------------------------------------------------------


#: One cooked line as ``cooked_line_rows`` returns it (``kitchen_sends`` / ``within_normal``
#: read these positions).
COOKED_LINE_FIELDS = (
    "order_id", "sent_at", "ready_at", "menu_item_id", "menu_item__name",
    "menu_item__cook_minutes",
)


def cooked_line_rows(lines) -> list[tuple]:
    """The cooked lines (sent, not void, the item's cooking time on) of the ``OrderLine``
    queryset ``lines`` as ``COOKED_LINE_FIELDS`` tuples. One query. Shared with Orders
    history (``reporting.orders_history``)."""
    qs = lines.filter(sent_at__isnull=False, menu_item__cooking_time=True).exclude(
        status=OrderLine.Status.VOID
    )
    return list(qs.order_by().values_list(*COOKED_LINE_FIELDS))


def _cooked_lines(
    tenant: Tenant, start: datetime, end: datetime, branch: Branch | None
) -> list[tuple]:
    """Cooked lines (not void, cooking time on) sent in [start, end]. One query."""
    qs = OrderLine.objects.for_tenant(tenant).filter(sent_at__gte=start, sent_at__lte=end)
    if branch is not None:
        qs = qs.filter(order__branch=branch)
    return cooked_line_rows(qs)


def _line_seconds(sent_at: datetime, ready_at: datetime | None) -> float | None:
    return None if ready_at is None else (ready_at - sent_at).total_seconds()


def kitchen_sends(lines: list[tuple]) -> tuple[list[dict], int]:
    """(counted sends, left_out) — a send = one order's lines with the same ``sent_at``.
    ``lines``: ``cooked_line_rows`` tuples; a counted send is ``{order_id, sent_at, seconds,
    lines}``."""
    groups: dict[tuple, list[tuple]] = defaultdict(list)
    for line in lines:
        groups[(line[0], line[1])].append(line)
    counted, left_out = [], 0
    for (order_id, sent_at), group in groups.items():
        readies = [line[2] for line in group]
        if any(r is None for r in readies):
            left_out += 1  # Ready never tapped for a cooked line
            continue
        seconds = (max(readies) - sent_at).total_seconds()
        if seconds < MIN_SECONDS or seconds > MAX_SECONDS:
            left_out += 1
            continue
        counted.append(
            {"order_id": order_id, "sent_at": sent_at, "seconds": seconds, "lines": group}
        )
    return counted, left_out


def within_normal(line: tuple, normals: dict) -> bool:
    """A cooked line was ready by its item's normal minutes + ``LATE_GRACE_MINUTES``
    (``normals`` from ``normal_times``). No normal → always; Ready never tapped → not."""
    normal = normals[line[3]].minutes if line[3] in normals else None
    if normal is None:
        return True  # no normal time: never late
    seconds = _line_seconds(line[1], line[2])
    return seconds is not None and seconds <= (normal + LATE_GRACE_MINUTES) * 60


def _slow_items(lines: list[tuple], normals: dict) -> list[dict]:
    """Items with ≥ 3 timed cooked lines (Ready tapped, 30 s – 90 min); late = over normal +
    5 min. Highest late % first, then items with a normal, then slowest, then name."""
    per_item: dict = defaultdict(list)
    names: dict = {}
    for line in lines:
        seconds = _line_seconds(line[1], line[2])
        if seconds is None or seconds < MIN_SECONDS or seconds > MAX_SECONDS:
            continue
        per_item[line[3]].append((line, seconds))
        names[line[3]] = line[4]
    rows = []
    for item_id, timed in per_item.items():
        if len(timed) < SLOW_ITEMS_MIN_LINES:
            continue
        normal = normals.get(item_id)
        normal_minutes = normal.minutes if normal else None
        # No normal → no line is ever over it → 0.0 (``normal_minutes`` null tells why).
        late = _percent(
            sum(1 for line, _s in timed if not within_normal(line, normals)), len(timed)
        )
        rows.append(
            {
                "menu_item_id": str(item_id),
                "name": names[item_id],
                "normal_minutes": normal_minutes,
                "normal_source": normal.source if normal else None,
                "usual_minutes": _median_minutes([s for _line, s in timed]),
                "late_percent": late,
                "made": len(timed),
            }
        )
    rows.sort(
        key=lambda r: (
            -r["late_percent"],
            r["normal_minutes"] is None,  # at the same late %, items with a normal first
            -(r["usual_minutes"] or 0),
            r["name"].casefold(),
            r["menu_item_id"],
        )
    )
    return rows[:SLOW_ITEMS_LIMIT]


def _kitchen_part(
    tenant: Tenant, lines: list[tuple], compare_lines: list[tuple], tz: ZoneInfo
) -> dict:
    cook_minutes = {line[3]: line[5] for line in lines}
    normals = normal_times(tenant, cook_minutes)
    counted, left_out = kitchen_sends(lines)
    compare_counted, _ = kitchen_sends(compare_lines)

    hours: dict[int, list[float]] = defaultdict(list)
    on_time = 0
    for send in counted:
        hours[send["sent_at"].astimezone(tz).hour].append(send["seconds"])
        if all(within_normal(line, normals) for line in send["lines"]):
            on_time += 1
    return {
        "available": tenant.has_feature(KDS_MODULE),
        "sends": len(counted),
        "left_out": left_out,
        "usual_minutes": _median_minutes([s["seconds"] for s in counted]),
        "compare_usual_minutes": _median_minutes([s["seconds"] for s in compare_counted]),
        "on_time_percent": _percent(on_time, len(counted)),
        "by_hour": [
            {
                "hour": hour,
                "sends": len(hours.get(hour, [])),
                "usual_minutes": _median_minutes(hours.get(hour, [])),
            }
            for hour in range(24)
        ],
        "slow_items": _slow_items(lines, normals),
    }


# --- report ---------------------------------------------------------------------------------


def build_service_speed_report(
    *,
    tenant: Tenant,
    day: date | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    branch: Branch | None = None,
) -> dict:
    tz_name = tenant.timezone or "Asia/Kolkata"
    tz = ZoneInfo(tz_name)
    start_day, end_day = resolve_report_period(
        tenant=tenant, day=day, date_from=date_from, date_to=date_to
    )
    start, end = _range_bounds(tenant, start_day, end_day)
    prev_from, prev_to = _compare_days(start_day, end_day)
    prev_start, prev_end = _range_bounds(tenant, prev_from, prev_to)

    compare_visits = _table_visits(tenant, prev_start, prev_end, branch)
    table = _table_part(tenant, start, end, branch, tz, compare_visits)
    kitchen = _kitchen_part(
        tenant,
        _cooked_lines(tenant, start, end, branch),
        _cooked_lines(tenant, prev_start, prev_end, branch),
        tz,
    )
    return {
        "date_from": start_day.isoformat(),
        "date_to": end_day.isoformat(),
        "timezone": tz_name,
        "branch": (
            {"id": str(branch.id), "code": branch.code, "name": branch.name}
            if branch is not None
            else None
        ),
        "branch_scope": "branch" if branch is not None else "all",
        "compare": {"date_from": prev_from.isoformat(), "date_to": prev_to.isoformat()},
        "table": table,
        "kitchen": kitchen,
    }


def serialize_service_speed_report(data: dict) -> dict:
    """Money as 2-place strings (like every report); minutes / percents stay numbers."""
    table = data["table"]
    return {
        **data,
        "table": {
            **table,
            "longest": [{**row, "bill_total": str(row["bill_total"])} for row in table["longest"]],
        },
    }
