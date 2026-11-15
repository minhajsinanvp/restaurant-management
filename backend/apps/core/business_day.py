"""The shop's business day (business-day.md): a day runs from ``Tenant.day_end_hour`` (default 05:00,
shop time zone) to the same hour the next morning, so a bill at 00:30 belongs to the night before.

Every sales / expense / report view groups days through these helpers, the same rule Day close
always used. The printed bill, invoice numbers, GST registers, the audit log and staff attendance
keep real calendar dates.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.utils import timezone

DEFAULT_DAY_END_HOUR = 5
MAX_DAY_END_HOUR = 8  # 00:00 .. 08:00 (later would eat a breakfast shift)
_TICK = timedelta(microseconds=1)


def shop_tz(tenant) -> ZoneInfo:
    try:
        return ZoneInfo(getattr(tenant, "timezone", "") or "Asia/Kolkata")
    except Exception:  # bad stored zone: never break a report
        return ZoneInfo("Asia/Kolkata")


def day_end_hour(tenant) -> int:
    raw = getattr(tenant, "day_end_hour", None)
    try:
        hour = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_DAY_END_HOUR
    return hour if 0 <= hour <= MAX_DAY_END_HOUR else DEFAULT_DAY_END_HOUR


def business_date_for(tenant, at: datetime | None = None) -> date:
    """The business day ``at`` (default now) belongs to: 14 Nov 00:30 → 13 Nov."""
    local = (at or timezone.now()).astimezone(shop_tz(tenant))
    return (local - timedelta(hours=day_end_hour(tenant))).date()


def business_today(tenant) -> date:
    return business_date_for(tenant)


def day_start(tenant, day: date) -> datetime:
    """When business day ``day`` starts (``day`` at the day-end hour, shop time)."""
    return datetime.combine(day, time(day_end_hour(tenant)), tzinfo=shop_tz(tenant))


def day_bounds(tenant, day_from: date, day_to: date | None = None) -> tuple[datetime, datetime]:
    """Inclusive ``(start, end)`` of business days ``day_from``..``day_to`` (for ``__gte`` /
    ``__lte``): 13 Nov with 05:00 → 13 Nov 05:00 .. 14 Nov 04:59:59.999999."""
    end_day = day_to or day_from
    return day_start(tenant, day_from), day_start(tenant, end_day + timedelta(days=1)) - _TICK


def day_window(tenant, day_from: date, day_to: date | None = None) -> tuple[datetime, datetime]:
    """Half-open ``[start, end)`` of the same days (for ``__gte`` / ``__lt``)."""
    end_day = day_to or day_from
    return day_start(tenant, day_from), day_start(tenant, end_day + timedelta(days=1))


def hour_order(tenant) -> list[int]:
    """Clock hours in business-day order: 05 .. 23, 00 .. 04 (Sales by hour)."""
    first = day_end_hour(tenant)
    return [(first + i) % 24 for i in range(24)]
