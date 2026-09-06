from __future__ import annotations

from uuid import UUID

from django.db.models import F

from apps.core.models import Tenant
from apps.inventory.models import RecipeComponent, StockItem


def list_stock_items(tenant: Tenant, *, active_only: bool = True):
    qs = StockItem.objects.for_tenant(tenant)
    if active_only:
        qs = qs.filter(is_active=True)
    return qs


def list_low_stock(tenant: Tenant):
    return (
        StockItem.objects.for_tenant(tenant)
        .filter(is_active=True)
        .filter(qty_on_hand__lte=F("reorder_level"))
    )


def list_recipe_components(tenant: Tenant, *, menu_item_id: UUID | str | None = None):
    qs = RecipeComponent.objects.for_tenant(tenant).select_related(
        "menu_item", "stock_item"
    )
    if menu_item_id:
        qs = qs.filter(menu_item_id=menu_item_id)
    return qs
