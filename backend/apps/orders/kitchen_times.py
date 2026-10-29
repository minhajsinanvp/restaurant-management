"""Kitchen times: learned / set normal minutes per menu item (service-speed.md § 2).

``learned`` = median of ``ready_at − sent_at`` (minutes, 1 decimal) over the item's non-void
lines sent in the last ``LEARN_DAYS`` days, when at least ``LEARN_MIN_LINES`` such lines
remain after dropping times under ``MIN_SECONDS`` and over ``MAX_SECONDS``; else the shop's
own ``cook_minutes``; else none (the item never counts as late).

One grouped query for any number of items (``PERCENTILE_CONT`` in Postgres), so menu lists,
the KDS and the report stay at a fixed number of queries.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable, Mapping

from django.db.models import Aggregate, Count, FloatField, Func
from django.utils import timezone

from apps.core.models import Tenant
from apps.orders.models import OrderLine

LEARN_DAYS = 30
LEARN_MIN_LINES = 5
MIN_SECONDS = 30  # a line under this was bumped by mistake / not really cooked
MAX_SECONDS = 90 * 60  # over this, Ready was tapped late (forgotten on the screen)
LATE_GRACE_MINUTES = 5  # a ticket is late once over normal + this (§ 3 on time, § 4 KDS)

SOURCE_LEARNED = "learned"
SOURCE_SET = "set"

_ONE_DECIMAL = Decimal("0.1")


class KitchenSeconds(Func):
    """``ready_at − sent_at`` in seconds (double precision)."""

    template = "EXTRACT(EPOCH FROM (%(expressions)s))::double precision"
    arg_joiner = " - "
    output_field = FloatField()

    def __init__(self, **extra):
        super().__init__("ready_at", "sent_at", **extra)


class Median(Aggregate):
    """``PERCENTILE_CONT(0.5)`` — the same value as ``statistics.median`` (mean of the two
    middle values for an even count). Postgres only, like the rest of the backend."""

    function = "PERCENTILE_CONT"
    name = "Median"
    template = "%(function)s(0.5) WITHIN GROUP (ORDER BY %(expressions)s)"
    output_field = FloatField()


def round_minutes(value: float | Decimal | None) -> float | None:
    """Minutes as a JSON number with 1 decimal, half-up (14.25 → 14.3); None stays None."""
    if value is None:
        return None
    return float(Decimal(str(value)).quantize(_ONE_DECIMAL, rounding=ROUND_HALF_UP))


def seconds_to_minutes(seconds: float | None) -> float | None:
    return None if seconds is None else round_minutes(Decimal(str(seconds)) / 60)


@dataclass(frozen=True)
class NormalTime:
    minutes: float | None  # the normal minutes in use (learned, else set, else None)
    source: str | None  # "learned" | "set" | None
    learned_minutes: float | None  # the learned median when ≥ LEARN_MIN_LINES lines, else None
    learned_lines: int  # lines in the learning window (after the 30 s / 90 min cut)


NO_NORMAL = NormalTime(minutes=None, source=None, learned_minutes=None, learned_lines=0)


def learned_minutes(
    tenant: Tenant, item_ids: Iterable | None = None, *, now: datetime | None = None
) -> dict:
    """``{menu_item_id: (median_minutes, lines)}`` for the shop's items with any usable line
    in the last ``LEARN_DAYS`` days (``item_ids`` None = every item). One query. ``median``
    is given whatever the count; callers apply ``LEARN_MIN_LINES``."""
    since = (now or timezone.now()) - timedelta(days=LEARN_DAYS)
    qs = (
        OrderLine.objects.for_tenant(tenant)
        .filter(sent_at__gte=since, ready_at__isnull=False)
        .exclude(status=OrderLine.Status.VOID)
        .alias(secs=KitchenSeconds())
        .filter(secs__gte=MIN_SECONDS, secs__lte=MAX_SECONDS)
    )
    if item_ids is not None:
        ids = list(item_ids)
        if not ids:
            return {}
        qs = qs.filter(menu_item_id__in=ids)
    rows = qs.order_by().values("menu_item_id").annotate(med=Median(KitchenSeconds()), n=Count("id"))
    return {row["menu_item_id"]: (seconds_to_minutes(row["med"]), row["n"]) for row in rows}


def normal_times(
    tenant: Tenant, cook_minutes: Mapping, *, now: datetime | None = None
) -> dict:
    """``{menu_item_id: NormalTime}`` for ``cook_minutes`` = ``{menu_item_id: cook_minutes |
    None}`` (the items' own set minutes, already loaded by the caller). One query."""
    learned = learned_minutes(tenant, cook_minutes.keys(), now=now)
    out = {}
    for item_id, set_minutes in cook_minutes.items():
        med, n = learned.get(item_id, (None, 0))
        learned_value = med if n >= LEARN_MIN_LINES else None
        if learned_value is not None:
            minutes, source = learned_value, SOURCE_LEARNED
        elif set_minutes:
            minutes, source = float(set_minutes), SOURCE_SET
        else:
            minutes, source = None, None
        out[item_id] = NormalTime(
            minutes=minutes, source=source, learned_minutes=learned_value, learned_lines=n
        )
    return out


def normal_times_for_items(tenant: Tenant, items: Iterable, *, now: datetime | None = None) -> dict:
    """``normal_times`` for loaded ``MenuItem`` objects (no extra query for their minutes)."""
    return normal_times(tenant, {item.id: item.cook_minutes for item in items}, now=now)


def kds_normal_minutes(tenant: Tenant, orders: Iterable) -> dict:
    """``{menu_item_id: minutes | None}`` for the lines of KDS ``orders`` (lines prefetched):
    None when the item's cooking time is off or it has no normal (service-speed.md § 4).
    Two queries whatever the ticket count (the items' switches + learned medians)."""
    from apps.catalog.models import MenuItem

    item_ids = {line.menu_item_id for order in orders for line in order.lines.all()}
    if not item_ids:
        return {}
    rows = list(
        MenuItem.objects.for_tenant(tenant)
        .filter(pk__in=item_ids)
        .values_list("id", "cooking_time", "cook_minutes")
    )
    cooked = {item_id: minutes for item_id, on, minutes in rows if on}
    normals = normal_times(tenant, cooked)
    return {item_id: (normals[item_id].minutes if item_id in normals else None) for item_id, _, _ in rows}
