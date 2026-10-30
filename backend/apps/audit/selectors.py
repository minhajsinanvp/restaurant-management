"""Audit log reads shared by the shop viewer and Superadmin Activity (audit.md § Viewer,
§ Shop viewer additions, § Superadmin Activity)."""
from __future__ import annotations

from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from django.db.models import Count, Q, QuerySet

from apps.audit.describe import (
    KIND_FILTERS,
    NEEDS_LOOK_ACTIONS,
    busy_price_rows,
    default_q,
    is_price_change,
    kind_counts,
    kind_q,
    needs_look_candidates_q,
    needs_look_reason,
)
from apps.audit.groups import ACTION_GROUPS
from apps.audit.models import AuditLog

DEFAULT_TZ = "Asia/Kolkata"
NEEDS_LOOK_ROWS = 8


class AuditFilterError(ValueError):
    """A bad query parameter → 400 ``validation_error``."""


def tz_of(tenant) -> ZoneInfo:
    return ZoneInfo(getattr(tenant, "timezone", "") or DEFAULT_TZ)


def parse_day(raw: str | None, name: str) -> date | None:
    value = (raw or "").strip()
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise AuditFilterError(f"{name} must be YYYY-MM-DD") from None


def in_days(qs: QuerySet, tz: ZoneInfo, start: date | None, end: date | None) -> QuerySet:
    """``created_at`` within whole days ``start``..``end`` in ``tz`` (either may be open)."""
    if start is not None:
        qs = qs.filter(created_at__gte=datetime.combine(start, time.min, tzinfo=tz))
    if end is not None:
        qs = qs.filter(created_at__lte=datetime.combine(end, time.max, tzinfo=tz))
    return qs


def parse_kind(raw: str | None) -> str:
    kind = (raw or "").strip()
    if kind and kind not in KIND_FILTERS:
        raise AuditFilterError(f"kind must be one of: {', '.join(KIND_FILTERS)}")
    return kind


def with_kind(qs: QuerySet, kind: str) -> QuerySet:
    return qs.filter(kind_q(kind)) if kind else qs


def with_action(qs: QuerySet, action: str) -> QuerySet:
    """Exact action, or a family prefix: ``order`` matches order.cancel, order.line.void."""
    if not action:
        return qs
    return qs.filter(Q(action=action) | Q(action__startswith=action.rstrip(".") + "."))


def with_group(qs: QuerySet, group: str) -> QuerySet:
    if not group:
        return qs
    if group not in ACTION_GROUPS:
        raise AuditFilterError(f"group must be one of: {', '.join(ACTION_GROUPS)}")
    return qs.filter(action__in=ACTION_GROUPS[group])


def hide_by_default(qs: QuerySet) -> QuerySet:
    """"All" (no kind / action / group): order and KOT rows are left out."""
    return qs.filter(default_q())


def counts(qs: QuerySet) -> dict[str, int]:
    """``meta.counts`` for these rows (one GROUP BY on action)."""
    pairs = qs.order_by().values_list("action").annotate(n=Count("id"))
    return kind_counts(pairs)


def needs_look(qs: QuerySet, limit: int = NEEDS_LOOK_ROWS) -> tuple[int, list[AuditLog]]:
    """(count, newest ``limit`` rows) of § Needs a look within ``qs``. Candidates come from a
    SQL pre-filter; the price rule's "bill closed within 2 h" is one more query."""
    candidates = list(
        qs.filter(action__in=NEEDS_LOOK_ACTIONS)
        .filter(needs_look_candidates_q())
        .select_related("actor", "tenant")
        .order_by("-created_at", "-id")
    )
    price_ids = [r.id for r in candidates if is_price_change(r)]
    busy = set(busy_price_rows(AuditLog.objects.filter(pk__in=price_ids))) if price_ids else set()
    flagged = [r for r in candidates if needs_look_reason(r, busy)]
    return len(flagged), flagged[:limit]


def page_rows(qs: QuerySet, offset: int, limit: int) -> list[AuditLog]:
    return list(qs.order_by("-created_at", "-id")[offset : offset + limit])


__all__ = [
    "AuditFilterError",
    "counts",
    "hide_by_default",
    "in_days",
    "needs_look",
    "page_rows",
    "parse_day",
    "parse_kind",
    "tz_of",
    "with_action",
    "with_group",
    "with_kind",
]
