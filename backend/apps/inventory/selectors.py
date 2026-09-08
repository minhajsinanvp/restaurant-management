from __future__ import annotations

from uuid import UUID

from django.db.models import F

from apps.core.models import Tenant
from apps.inventory.models import RecipeComponent, StockItem, StockMovement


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


def list_movements(
    tenant: Tenant,
    *,
    stock_item_id: UUID | str | None = None,
    kind: str | None = None,
    limit: int = 100,
):
    qs = (
        StockMovement.objects.for_tenant(tenant)
        .select_related("stock_item")
        .order_by("-created_at")
    )
    if stock_item_id:
        qs = qs.filter(stock_item_id=stock_item_id)
    if kind:
        qs = qs.filter(kind=kind)
    limit = max(1, min(int(limit or 100), 500))
    return qs[:limit]


def list_recipe_components(tenant: Tenant, *, menu_item_id: UUID | str | None = None):
    qs = RecipeComponent.objects.for_tenant(tenant).select_related(
        "menu_item", "stock_item"
    )
    if menu_item_id:
        qs = qs.filter(menu_item_id=menu_item_id)
    return qs
