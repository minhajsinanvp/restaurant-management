"""Waiter rings (waiter-rings.md): the order taker's "food served?", "ask for more or close the
bill" and "check the parcel" reminders, and the Served / snooze / Done taps behind them."""
from __future__ import annotations

from datetime import datetime, timedelta

from django.db import transaction
from django.db.models import Count, Max, Q
from django.utils import timezone

from apps.core.models import Tenant, User
from apps.orders.models import Order, OrderLine
from apps.orders.services import _refresh_order_status_from_lines

KINDS = ("food", "table", "parcel")
#: The waiter's snooze (§ 4); the ring minutes are checked in core/ops_waiter_rings.py.
SNOOZE_MIN, SNOOZE_MAX = 1, 60
#: Orders looked at: made in the last day. A ring whose start is older than the window stops.
RING_LOOKBACK = timedelta(hours=24)
RING_WINDOW = timedelta(hours=6)
#: How often the app asks (§ 5): every minute while a ring is on, else every 5 minutes.
CHECK_EVERY_S = 60
CHECK_EVERY_OFF_S = 300

_FIRED = (OrderLine.Status.PREPARING, OrderLine.Status.READY, OrderLine.Status.SERVED)
_NOT_VOID = ~Q(lines__status=OrderLine.Status.VOID)


def ring_settings(tenant: Tenant) -> dict:
    """``{food|table|parcel: {on, minutes}}`` from the shop's superadmin settings."""
    return {
        kind: {
            "on": bool(getattr(tenant, f"ring_{kind}_on")),
            "minutes": int(getattr(tenant, f"ring_{kind}_minutes")),
        }
        for kind in KINDS
    }


def ring_for(order: Order, *, last_send: datetime | None, settings: dict, now: datetime) -> dict | None:
    """The order's due ring ``{kind, since, due_at, minutes}``, or None (§ 5)."""
    if last_send is None or order.is_quick_bill:
        return None
    sent_since_served = order.served_at is None or order.served_at < last_send
    if order.table_id is None:
        # Takeaway: pay-first shops close the bill before the parcel is handed over.
        if order.status not in (*Order.ACTIVE_STATUSES, Order.Status.BILLED) or not sent_since_served:
            return None
        kind, since = "parcel", last_send
    else:
        if order.status not in Order.ACTIVE_STATUSES:
            return None
        kind, since = ("food", last_send) if sent_since_served else ("table", order.served_at)
    rule = settings[kind]
    if not rule["on"]:
        return None
    due_at = since + timedelta(minutes=rule["minutes"])
    if now < due_at or since < now - RING_WINDOW:
        return None
    if order.ring_closed_at is not None and order.ring_closed_at >= due_at:
        return None
    if order.ring_quiet_until is not None and now < order.ring_quiet_until:
        return None
    return {"kind": kind, "since": since, "due_at": due_at, "minutes": rule["minutes"]}


def ring_feed(*, tenant: Tenant, user: User, now: datetime | None = None) -> dict:
    """``GET /orders/rings/``: the shop's ring settings and ``user``'s due rings, oldest first."""
    now = now or timezone.now()
    settings = ring_settings(tenant)
    enabled = any(rule["on"] for rule in settings.values())
    rings: list[dict] = []
    if enabled:
        orders = (
            Order.objects.for_tenant(tenant)
            .filter(
                taken_by=user,
                is_quick_bill=False,
                created_at__gte=now - RING_LOOKBACK,
                status__in=(*Order.ACTIVE_STATUSES, Order.Status.BILLED),
            )
            .annotate(
                last_send=Max("lines__sent_at", filter=_NOT_VOID),
                item_count=Count("lines", filter=_NOT_VOID),
            )
        )
        for order in orders:
            ring = ring_for(order, last_send=order.last_send, settings=settings, now=now)
            if ring is None:
                continue
            rings.append(
                {
                    "key": f"{order.id}:{ring['kind']}:{ring['due_at'].isoformat()}",
                    "order_id": str(order.id),
                    "number": order.number,
                    "kind": ring["kind"],
                    "table_id": str(order.table_id) if order.table_id else None,
                    "table_label": order.table_label if order.table_id else "",
                    "token_label": order.token_label,
                    "since": ring["since"],
                    "due_at": ring["due_at"],
                    "minutes": ring["minutes"],
                    "items": order.item_count,
                }
            )
        rings.sort(key=lambda r: r["due_at"])
    return {
        "enabled": enabled,
        "check_every_s": CHECK_EVERY_S if enabled else CHECK_EVERY_OFF_S,
        "settings": settings,
        "rings": rings,
    }


@transaction.atomic
def mark_served(*, tenant: Tenant, order: Order) -> Order:
    """``POST /orders/<id>/served/`` (§ 3): every sent dish → served, ``served_at`` = now.

    ``ready_at`` stays as it is: it is the kitchen's Ready time (service-speed.md § 1), not the
    waiter's tap. Raises ``ValueError`` for a cancelled / merged order or nothing sent yet."""
    order = Order.objects.select_for_update().get(pk=order.pk, tenant=tenant)
    if order.status in (Order.Status.CANCELLED, Order.Status.MERGED):
        raise ValueError(f"Order is {order.status}")
    if not order.lines.filter(status__in=_FIRED).exists():
        raise ValueError("Nothing was sent to the kitchen yet.")
    now = timezone.now()
    order.lines.filter(
        status__in=(OrderLine.Status.PREPARING, OrderLine.Status.READY)
    ).update(status=OrderLine.Status.SERVED, updated_at=now)
    order.served_at = now
    order.ring_quiet_until = None
    order.save(update_fields=["served_at", "ring_quiet_until", "updated_at"])
    _refresh_order_status_from_lines(order)
    return order


def set_ring(*, tenant: Tenant, order: Order, snooze_minutes: int | None = None, done: bool = False) -> dict:
    """``POST /orders/<id>/ring/`` (§ 4): snooze the order's ring, or Done (no ring due before
    now comes back). Only the ring fields change; ``updated_at`` is left alone."""
    now = timezone.now()
    if done:
        changes = {"ring_closed_at": now}
    else:
        changes = {"ring_quiet_until": now + timedelta(minutes=int(snooze_minutes or 0))}
    Order.objects.for_tenant(tenant).filter(pk=order.pk).update(**changes)
    order.refresh_from_db(fields=["ring_quiet_until", "ring_closed_at"])
    return {
        "order_id": str(order.id),
        "ring_quiet_until": order.ring_quiet_until,
        "ring_closed_at": order.ring_closed_at,
    }
