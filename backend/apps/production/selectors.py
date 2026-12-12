"""Production vs Sales read side — production-vs-sales.md § API."""
from __future__ import annotations

from decimal import Decimal

from apps.catalog.models import MenuItem, MenuItemVariant
from apps.core.models import Tenant
from apps.production.costing import (
    HUNDRED,
    DishRecipe,
    load_recipes,
    size_cost,
    usable_cost,
)
from apps.production.models import ProductionDish, ProductionRecipeLine

ONEPLACE = Decimal("0.1")


def _s(value) -> str | None:
    return None if value is None else str(value)


def _pct(cost, price) -> str | None:
    if cost is None or not price:
        return None
    return str((Decimal(cost) / Decimal(price) * HUNDRED).quantize(ONEPLACE))


def _sizes(item: MenuItem, variants: list[MenuItemVariant], recipe: DishRecipe) -> list[dict]:
    """One row per active size (or one row for a dish without sizes) with its plate cost."""
    rows = [(v.id, v.name, v.price, v.recipe_share) for v in variants if v.is_active]
    if not rows:
        rows = [(None, "", item.base_price, Decimal("1"))]
    out = []
    for vid, name, price, share in rows:
        sc = size_cost(recipe, vid, share)
        out.append(
            {
                "variant_id": _s(vid),
                "name": name,
                "price": _s(price),
                "recipe_share": _s(share),
                "own_recipe": bool(sc and sc.own),
                "cost_min": _s(sc and sc.cost_min),
                "cost_normal": _s(sc and sc.cost_normal),
                "cost_max": _s(sc and sc.cost_max),
                "cost_pct": _pct(sc and sc.cost_normal, price),
                "missing_costs": sc.missing if sc else [],
            }
        )
    return out


def _variants_by_item(tenant: Tenant, item_ids) -> dict:
    out: dict = {}
    for v in (
        MenuItemVariant.objects.for_tenant(tenant)
        .filter(item_id__in=list(item_ids))
        .order_by("sort_order", "price", "name")
    ):
        out.setdefault(v.item_id, []).append(v)
    return out


def recipe_list(tenant: Tenant) -> list[dict]:
    """Every active dish with its recipe summary, menu order (Production › Recipes list)."""
    items = list(
        MenuItem.objects.for_tenant(tenant)
        .filter(is_active=True)
        .select_related("category")
        .order_by("category__sort_order", "category__name", "name")
    )
    ids = [i.id for i in items]
    recipes = load_recipes(tenant, ids)
    variants = _variants_by_item(tenant, ids)
    dishes = {
        d.menu_item_id: d for d in ProductionDish.objects.for_tenant(tenant).filter(menu_item_id__in=ids)
    }
    out = []
    for item in items:
        recipe = recipes.get(item.id, DishRecipe())
        dish = dishes.get(item.id)
        out.append(
            {
                "menu_item_id": str(item.id),
                "name": item.name,
                "category": item.category.name if item.category_id else "",
                "currency_code": item.currency_code,
                "make_mode": dish.make_mode if dish else ProductionDish.MakeMode.PIECE,
                "has_recipe": not recipe.empty,
                "line_count": len(recipe.base) + sum(len(v) for v in recipe.sizes.values()),
                "sizes": _sizes(item, variants.get(item.id, []), recipe),
            }
        )
    return out


def recipe_detail(tenant: Tenant, menu_item: MenuItem) -> dict:
    recipe = load_recipes(tenant, [menu_item.id]).get(menu_item.id, DishRecipe())
    variants = _variants_by_item(tenant, [menu_item.id]).get(menu_item.id, [])
    dish = ProductionDish.objects.for_tenant(tenant).filter(menu_item=menu_item).first()
    rows = (
        ProductionRecipeLine.objects.for_tenant(tenant)
        .filter(menu_item=menu_item)
        .select_related("stock_item")
        .order_by("variant__sort_order", "stock_item__name")
    )
    return {
        "menu_item_id": str(menu_item.id),
        "name": menu_item.name,
        "currency_code": menu_item.currency_code,
        "make_mode": dish.make_mode if dish else ProductionDish.MakeMode.PIECE,
        "extra_cost_per_sale": str(dish.extra_cost_per_sale if dish else Decimal("0.00")),
        "has_recipe": not recipe.empty,
        "sizes": _sizes(menu_item, variants, recipe),
        "lines": [
            {
                "id": str(r.id),
                "variant_id": _s(r.variant_id),
                "stock_item_id": str(r.stock_item_id),
                "stock_item_name": r.stock_item.name,
                "unit": r.stock_item.unit,
                "cost_per_unit": _s(r.stock_item.cost_per_unit),
                "usable_pct": str(r.stock_item.usable_pct),
                "usable_cost": _s(
                    None
                    if (u := usable_cost(r.stock_item.cost_per_unit, r.stock_item.usable_pct)) is None
                    else u.quantize(Decimal("0.01"))
                ),
                "is_active": r.stock_item.is_active,
                "qty_min": str(r.qty_min),
                "qty_normal": str(r.qty_normal),
                "qty_max": str(r.qty_max),
            }
            for r in rows
        ],
    }
