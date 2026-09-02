"""Post-serve guest check + beverage upsell helpers."""

from __future__ import annotations

import re
from datetime import timedelta

from django.utils import timezone

from apps.catalog.models import MenuItem

# After SERVED, remind staff to check if food is OK and offer drinks.
FOLLOW_UP_AFTER = timedelta(minutes=5)

_DRINK_CAT = re.compile(
    r"beverage|drink|juice|coffee|tea|shake|soda|cooler|mocktail|lassi|lime|chai",
    re.I,
)


def follow_up_due(order, now=None) -> bool:
    if order.status != "SERVED" or order.follow_up_at or not order.served_at:
        return False
    now = now or timezone.now()
    return now >= order.served_at + FOLLOW_UP_AFTER


def drink_suggestions_for_order(order, limit: int = 6) -> list[dict]:
    """Available beverage-category items not already on this order."""
    ordered_names = {i.name.strip().lower() for i in order.items.all()}
    ordered_ids = {i.menu_item_id for i in order.items.all() if i.menu_item_id}

    qs = (
        MenuItem.objects.filter(
            tenant_id=order.tenant_id,
            available=True,
            category__is_active=True,
        )
        .select_related("category")
        .order_by("-is_favourite", "name")
    )

    out: list[dict] = []
    for item in qs:
        if not _DRINK_CAT.search(item.category.name or ""):
            continue
        if item.id in ordered_ids:
            continue
        if item.name.strip().lower() in ordered_names:
            continue
        out.append(
            {
                "id": str(item.id),
                "name": item.name,
                "price": item.price,
                "is_veg": item.is_veg,
                "category_name": item.category.name,
            }
        )
        if len(out) >= limit:
            break
    return out
