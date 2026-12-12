"""Dish cost from the Production recipe — production-vs-sales.md § 1. Setup.

Cost per usable unit = ``cost_per_unit ÷ (usable_pct / 100)``. A size uses its own lines when
it has any, else the base lines × its ``recipe_share``. The dish's fixed extra cost
(``ProductionDish.extra_cost_per_sale``) is added × the share either way.
Shared by the recipe screen and Reports › Profit per item.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from apps.core.models import Tenant

ZERO = Decimal("0")
ONE = Decimal("1")
HUNDRED = Decimal("100")
TWOPLACES = Decimal("0.01")


def money(value: Decimal) -> Decimal:
    return Decimal(value).quantize(TWOPLACES, rounding=ROUND_HALF_UP)


def usable_cost(cost_per_unit, usable_pct) -> Decimal | None:
    """Cost of one usable unit (₹47.06 for onion ₹40 at 85 %); None when no unit cost."""
    if cost_per_unit is None:
        return None
    pct = Decimal(usable_pct or HUNDRED)
    if pct <= 0:
        return None
    return Decimal(cost_per_unit) * HUNDRED / pct


@dataclass
class Line:
    stock_item_id: object
    name: str
    qty_min: Decimal
    qty_normal: Decimal
    qty_max: Decimal
    unit_cost: Decimal | None  # per usable unit


@dataclass
class DishRecipe:
    extra: Decimal = ZERO
    base: list[Line] = field(default_factory=list)
    sizes: dict = field(default_factory=dict)  # variant_id → [Line]

    @property
    def empty(self) -> bool:
        return not self.base and not self.sizes and not self.extra


@dataclass
class SizeCost:
    own: bool  # the size's own lines (else base × share)
    lines: list[Line]
    share: Decimal
    cost_min: Decimal | None
    cost_normal: Decimal | None
    cost_max: Decimal | None
    missing: list[str]  # stock names with no unit cost


def size_cost(recipe: DishRecipe, variant_id=None, share=None) -> SizeCost | None:
    """Cost of one plate of a size; None when the dish has no recipe and no extra cost."""
    if recipe.empty:
        return None
    own_lines = recipe.sizes.get(variant_id) if variant_id is not None else None
    if own_lines:
        lines, mult, own = own_lines, ONE, True
    else:
        lines, mult, own = recipe.base, Decimal(share if share is not None else ONE), False
    missing = sorted({ln.name for ln in lines if ln.unit_cost is None})
    extra = recipe.extra * (Decimal(share) if share is not None else ONE)
    if missing:
        return SizeCost(own, lines, mult, None, None, None, missing)

    def total(attr: str) -> Decimal:
        return money(sum((getattr(ln, attr) * ln.unit_cost * mult for ln in lines), ZERO) + extra)

    return SizeCost(own, lines, mult, total("qty_min"), total("qty_normal"), total("qty_max"), [])


def load_recipes(tenant: Tenant, menu_item_ids) -> dict:
    """``{menu_item_id: DishRecipe}`` for the given items — two queries."""
    from apps.production.models import ProductionDish, ProductionRecipeLine

    ids = list(menu_item_ids)
    out: dict = {}
    if not ids:
        return out
    for dish in ProductionDish.objects.for_tenant(tenant).filter(menu_item_id__in=ids):
        out.setdefault(dish.menu_item_id, DishRecipe()).extra = Decimal(dish.extra_cost_per_sale)
    rows = (
        ProductionRecipeLine.objects.for_tenant(tenant)
        .filter(menu_item_id__in=ids)
        .select_related("stock_item")
        .order_by("stock_item__name", "stock_item_id")
    )
    for row in rows:
        s = row.stock_item
        line = Line(
            stock_item_id=s.id,
            name=s.name,
            qty_min=row.qty_min,
            qty_normal=row.qty_normal,
            qty_max=row.qty_max,
            unit_cost=usable_cost(s.cost_per_unit, s.usable_pct),
        )
        recipe = out.setdefault(row.menu_item_id, DishRecipe())
        if row.variant_id is None:
            recipe.base.append(line)
        else:
            recipe.sizes.setdefault(row.variant_id, []).append(line)
    return out
