"""Production vs Sales write side — production-vs-sales.md § 1. Setup."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction

from apps.catalog.models import MenuItem, MenuItemVariant
from apps.core.models import Tenant
from apps.inventory.models import StockItem
from apps.production.models import (
    EXTRA_COST_MAX,
    MAX_LINES,
    QTY_MAX,
    QTY_MIN,
    ProductionDish,
    ProductionRecipeLine,
)

MODULE = "inventory.production"


class RecipeError(ValueError):
    def __init__(self, message: str, field: str | None = None):
        super().__init__(message)
        self.field = field


@dataclass
class LineIn:
    stock_item_id: object
    variant_id: object | None
    qty_normal: Decimal
    qty_min: Decimal | None = None
    qty_max: Decimal | None = None


def _qty(value, label: str) -> Decimal:
    q = Decimal(str(value))
    if q < QTY_MIN or q > QTY_MAX:
        raise RecipeError(f"{label} must be from {QTY_MIN} to {QTY_MAX}")
    return q


def _snapshot(tenant: Tenant, menu_item: MenuItem) -> list[dict]:
    rows = (
        ProductionRecipeLine.objects.for_tenant(tenant)
        .filter(menu_item=menu_item)
        .select_related("stock_item", "variant")
        .order_by("variant__sort_order", "variant__name", "stock_item__name")
    )
    return [
        {
            "size": r.variant.name if r.variant_id else "",
            "name": r.stock_item.name,
            "unit": r.stock_item.unit,
            "min": str(r.qty_min),
            "qty": str(r.qty_normal),
            "max": str(r.qty_max),
        }
        for r in rows
    ]


@transaction.atomic
def save_recipe(
    *,
    tenant: Tenant,
    menu_item: MenuItem,
    lines: list[LineIn],
    make_mode: str | None = None,
    extra_cost_per_sale: Decimal | None = None,
) -> dict:
    """Replace the dish's whole recipe (all sizes) and its settings. Returns the audit change:
    ``{"before": [...], "after": [...], "make_mode", "extra_cost_per_sale", "changed"}``."""
    if menu_item.tenant_id != tenant.id:
        raise RecipeError("Dish not found")
    if len(lines) > MAX_LINES:
        raise RecipeError(f"A recipe can have at most {MAX_LINES} lines")

    variants = {
        v.id: v for v in MenuItemVariant.objects.for_tenant(tenant).filter(item=menu_item)
    }
    stock_ids = {ln.stock_item_id for ln in lines}
    stock = {
        s.id: s for s in StockItem.objects.for_tenant(tenant).filter(id__in=stock_ids)
    }
    in_recipe = set(
        ProductionRecipeLine.objects.for_tenant(tenant)
        .filter(menu_item=menu_item)
        .values_list("stock_item_id", flat=True)
    )

    seen: set = set()
    clean: list[tuple] = []
    for ln in lines:
        s = stock.get(ln.stock_item_id)
        if s is None:
            raise RecipeError("Stock item not found", "lines")
        if not s.is_active and s.id not in in_recipe:
            raise RecipeError(f"{s.name} is removed from stock", "lines")
        if ln.variant_id is not None and ln.variant_id not in variants:
            raise RecipeError("Size not found on this dish", "lines")
        key = (ln.variant_id, s.id)
        if key in seen:
            raise RecipeError(f"{s.name} is in the same recipe twice", "lines")
        seen.add(key)
        normal = _qty(ln.qty_normal, f"{s.name}: normal amount")
        low = normal if ln.qty_min is None else _qty(ln.qty_min, f"{s.name}: lowest amount")
        high = normal if ln.qty_max is None else _qty(ln.qty_max, f"{s.name}: highest amount")
        if not (low <= normal <= high):
            raise RecipeError(f"{s.name}: lowest ≤ normal ≤ highest", "lines")
        clean.append((ln.variant_id, s, low, normal, high))

    before = _snapshot(tenant, menu_item)
    dish, _ = ProductionDish.objects.get_or_create(tenant=tenant, menu_item=menu_item)
    old_mode, old_extra = dish.make_mode, dish.extra_cost_per_sale
    if make_mode is not None:
        if make_mode not in ProductionDish.MakeMode.values:
            raise RecipeError("Make mode must be piece or pot", "make_mode")
        dish.make_mode = make_mode
    if extra_cost_per_sale is not None:
        extra = Decimal(str(extra_cost_per_sale))
        if extra < 0 or extra > EXTRA_COST_MAX:
            raise RecipeError(f"Other cost must be from 0 to {EXTRA_COST_MAX}", "extra_cost_per_sale")
        dish.extra_cost_per_sale = extra
    dish.save()

    ProductionRecipeLine.objects.for_tenant(tenant).filter(menu_item=menu_item).delete()
    ProductionRecipeLine.objects.bulk_create(
        [
            ProductionRecipeLine(
                tenant=tenant,
                menu_item=menu_item,
                variant=variants.get(vid) if vid is not None else None,
                stock_item=s,
                qty_min=low,
                qty_normal=normal,
                qty_max=high,
            )
            for vid, s, low, normal, high in clean
        ]
    )
    after = _snapshot(tenant, menu_item)
    return {
        "before": before,
        "after": after,
        "make_mode": dish.make_mode,
        "extra_cost_per_sale": str(dish.extra_cost_per_sale),
        "changed": before != after
        or old_mode != dish.make_mode
        or Decimal(old_extra) != Decimal(dish.extra_cost_per_sale),
    }


@transaction.atomic
def delete_recipe(*, tenant: Tenant, menu_item: MenuItem) -> list[dict]:
    """Remove the dish's recipe and settings; returns the lines it had ([] = nothing to do)."""
    lines = _snapshot(tenant, menu_item)
    had_dish = ProductionDish.objects.for_tenant(tenant).filter(menu_item=menu_item).exists()
    ProductionRecipeLine.objects.for_tenant(tenant).filter(menu_item=menu_item).delete()
    ProductionDish.objects.for_tenant(tenant).filter(menu_item=menu_item).delete()
    if not lines and not had_dish:
        raise RecipeError("This dish has no recipe")
    return lines
