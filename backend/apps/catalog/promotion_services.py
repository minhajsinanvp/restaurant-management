"""Promote an item — docs/v2/types/promote-item.md.

A promotion is on while ``stopped_at`` is null and ``ends_at`` (the shop's next day end) is in
the future. Reads never wait for the day-end task: they compare ``ends_at`` with now. At most
one open row per item (``catalog_promotion_one_open_per_item``); a toggle locks the item row.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta
from datetime import timezone as dt_timezone
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import F, Prefetch, Q
from django.utils import timezone

from apps.catalog.models import MenuItem, MenuItemPromotion
from apps.core.models import Tenant, User

END_ACTION = "catalog.item.promote_end"


def _shop_tz(tenant: Tenant) -> ZoneInfo:
    try:
        return ZoneInfo(tenant.timezone or "Asia/Kolkata")
    except Exception:
        return ZoneInfo("Asia/Kolkata")


def day_end_after(tenant: Tenant, at: datetime) -> datetime:
    """The shop's next day end (``Tenant.day_end_hour``, default 05:00) strictly after ``at``:
    15:10 → 05:00 the next morning, 01:30 → 05:00 the same morning (business-day.md)."""
    from apps.core.business_day import day_end_hour

    hour = day_end_hour(tenant)
    tz = _shop_tz(tenant)
    local = at.astimezone(tz)
    end = datetime.combine(local.date(), time(hour), tzinfo=tz)
    if local >= end:
        end = datetime.combine(local.date() + timedelta(days=1), time(hour), tzinfo=tz)
    return end.astimezone(dt_timezone.utc)


def on_now_q(now: datetime | None = None) -> Q:
    return Q(stopped_at__isnull=True, ends_at__gt=now or timezone.now())


def open_promotions_prefetch(now: datetime | None = None) -> Prefetch:
    """``item.open_promotions`` = [the promotion on now] or [] — one query for a whole list."""
    return Prefetch(
        "promotions",
        queryset=MenuItemPromotion.objects.filter(on_now_q(now)).select_related("started_by"),
        to_attr="open_promotions",
    )


def current_promotion(item: MenuItem) -> MenuItemPromotion | None:
    rows = getattr(item, "open_promotions", None)
    if rows is None:
        return item.promotions.filter(on_now_q()).select_related("started_by").first()
    return rows[0] if rows else None


def list_promoted(tenant: Tenant, now: datetime | None = None):
    """Promotions on now for active items, in menu order (``GET /catalog/items/promoted/``)."""
    return (
        MenuItemPromotion.objects.for_tenant(tenant)
        .filter(on_now_q(now), menu_item__is_active=True)
        .select_related("started_by")
        .order_by("menu_item__sort_order", "menu_item__name")
    )


def _lock_item(item: MenuItem) -> None:
    MenuItem.objects.select_for_update().filter(pk=item.pk).values_list("pk", flat=True).first()


@transaction.atomic
def start_promotion(
    *, tenant: Tenant, item: MenuItem, user: User | None, now: datetime | None = None
) -> tuple[MenuItemPromotion, bool]:
    """(promotion, created). Already on → that row back, nothing changes."""
    now = now or timezone.now()
    _lock_item(item)
    rows = MenuItemPromotion.objects.for_tenant(tenant).filter(menu_item=item)
    current = rows.filter(on_now_q(now)).select_related("started_by").first()
    if current is not None:
        return current, False
    # A row past its day end the hourly task hasn't closed yet frees the one-open slot.
    rows.filter(stopped_at__isnull=True, ends_at__lte=now).update(
        stopped_at=F("ends_at"), end_reason=MenuItemPromotion.EndReason.DAY_END, updated_at=now
    )
    promotion = MenuItemPromotion.objects.create(
        tenant=tenant,
        menu_item=item,
        started_at=now,
        ends_at=day_end_after(tenant, now),
        started_by=user,
    )
    return promotion, True


@transaction.atomic
def stop_promotion(
    *,
    tenant: Tenant,
    item: MenuItem,
    user: User | None,
    reason: str = MenuItemPromotion.EndReason.STOPPED,
    now: datetime | None = None,
) -> MenuItemPromotion | None:
    """The stopped row, or ``None`` when the item was not promoted."""
    now = now or timezone.now()
    _lock_item(item)
    current = (
        MenuItemPromotion.objects.for_tenant(tenant)
        .filter(on_now_q(now), menu_item=item)
        .first()
    )
    if current is None:
        return None
    current.stopped_at = now
    current.end_reason = reason
    current.stopped_by = user
    current.save(update_fields=["stopped_at", "end_reason", "stopped_by", "updated_at"])
    return current


def end_expired_promotions(now: datetime | None = None) -> int:
    """Day-end task: close every open row past its ``ends_at`` (``stopped_at = ends_at``,
    ``day_end``) with one ``catalog.item.promote_end`` audit row per shop. Idempotent."""
    from apps.audit.services import record_audit

    now = now or timezone.now()
    expired = MenuItemPromotion.objects.filter(stopped_at__isnull=True, ends_at__lte=now)
    ended = 0
    for tenant_id in set(expired.values_list("tenant_id", flat=True)):
        with transaction.atomic():
            rows = list(
                expired.filter(tenant_id=tenant_id)
                .select_for_update(of=("self",))
                .select_related("menu_item", "tenant")
                .order_by("ends_at", "menu_item__name")
            )
            if not rows:
                continue
            MenuItemPromotion.objects.filter(pk__in=[r.pk for r in rows]).update(
                stopped_at=F("ends_at"),
                end_reason=MenuItemPromotion.EndReason.DAY_END,
                updated_at=now,
            )
            ended += len(rows)
            record_audit(
                action=END_ACTION,
                tenant=rows[0].tenant,
                object_type="MenuItem",
                object_id=str(rows[0].menu_item_id) if len(rows) == 1 else "",
                payload={
                    "item_ids": [str(r.menu_item_id) for r in rows],
                    "names": [r.menu_item.name for r in rows],
                    "ended_at": rows[-1].ends_at.isoformat(),
                },
            )
    return ended


def promotion_windows(promotions, now: datetime) -> dict:
    """``{promotion_id: (start, end, ended_at | None, end_reason)}``: ``end`` is when it really
    stopped, ``now`` while on; a row past its day end the task hasn't closed counts as ended
    then (``day_end``)."""
    out = {}
    for p in promotions:
        if p.stopped_at is not None:
            out[p.id] = (p.started_at, p.stopped_at, p.stopped_at, p.end_reason)
        elif p.ends_at <= now:
            out[p.id] = (p.started_at, p.ends_at, p.ends_at, MenuItemPromotion.EndReason.DAY_END)
        else:
            out[p.id] = (p.started_at, now, None, "")
    return out
