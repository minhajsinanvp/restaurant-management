"""Item profit report — docs/v2/types/reporting.md § Item profit.

One row per (menu item, size) sold on closed bills in the period: revenue is the lines'
taxable value (after item and bill discounts, before GST), cost is TODAY's Production recipe
(normal amounts; a size's own recipe or the base × its share) × the stock's cost per usable unit,
plus the dish's fixed other cost (production-vs-sales.md). Three queries whatever the number of
items: the grouped bill lines and the Production dishes + recipe lines of the items sold.
"""
from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import F, Sum
from django.db.models.functions import Coalesce

from apps.billing.models import Invoice, InvoiceLine
from apps.core.models import Branch, Tenant
from apps.production.costing import DishRecipe, load_recipes, size_cost
from apps.reporting.services import _range_bounds, resolve_report_period

ZERO = Decimal("0")
ONE = Decimal("1")
TWOPLACES = Decimal("0.01")
ONEPLACE = Decimal("0.1")
HUNDRED = Decimal("100")

STATUS_OK = "ok"
STATUS_NO_RECIPE = "no_recipe"
STATUS_MISSING_COST = "missing_cost"

_MONEY_KEYS = ("revenue", "unit_cost", "cost", "profit")


def _money(value: Decimal) -> Decimal:
    return Decimal(value).quantize(TWOPLACES, rounding=ROUND_HALF_UP)


def _margin(profit: Decimal, revenue: Decimal) -> Decimal | None:
    """profit / revenue × 100, 1 place half-up; None when nothing was earned."""
    if not revenue:
        return None
    return (profit / revenue * HUNDRED).quantize(ONEPLACE, rounding=ROUND_HALF_UP)


def _row(line: dict, recipe: DishRecipe) -> dict:
    quantity = line["quantity"]
    revenue = _money(line["revenue"])
    row = {
        "menu_item_id": line["menu_item_id"],
        "variant_id": line["variant_id"],
        "name": line["name"],
        "variant_name": line["variant_name"] or "",
        "quantity": quantity,
        "revenue": revenue,
        "unit_cost": None,
        "cost": None,
        "profit": None,
        "margin_pct": None,
        "cost_status": STATUS_NO_RECIPE,
        "missing_costs": [],
    }
    share = line["share"] if line["variant_id"] is not None else ONE
    sc = size_cost(recipe, line["variant_id"], share)
    if sc is None:
        return row
    if sc.missing:
        row["cost_status"] = STATUS_MISSING_COST
        row["missing_costs"] = sc.missing
        return row
    unit_cost = _money(sc.cost_normal)
    cost = _money(unit_cost * quantity)
    profit = revenue - cost
    row.update(
        unit_cost=unit_cost,
        cost=cost,
        profit=profit,
        margin_pct=_margin(profit, revenue),
        cost_status=STATUS_OK,
    )
    return row


def _sort_key(row: dict):
    """Costed rows by profit (highest first), then rows without a cost by revenue."""
    costed = row["cost_status"] == STATUS_OK
    return (
        0 if costed else 1,
        -(row["profit"] if costed else row["revenue"]),
        row["name"],
        row["variant_name"],
        str(row["menu_item_id"]),
    )


def build_item_profit_report(
    *,
    tenant: Tenant,
    day: date | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    branch: Branch | None = None,
) -> dict:
    start_day, end_day = resolve_report_period(
        tenant=tenant, day=day, date_from=date_from, date_to=date_to
    )
    start, end = _range_bounds(tenant, start_day, end_day)

    lines = InvoiceLine.objects.for_tenant(tenant).filter(
        invoice__status=Invoice.Status.CLOSED,
        invoice__closed_at__gte=start,
        invoice__closed_at__lte=end,
    )
    if branch is not None:
        lines = lines.filter(invoice__branch=branch)
    # Names and the size share are functions of the ids, so grouping on them too keeps one
    # row per (item, size) and saves a query each.
    grouped = list(
        lines.order_by()
        .values(
            "menu_item_id",
            "variant_id",
            name=F("menu_item__name"),
            variant_name=F("variant__name"),
            share=F("variant__recipe_share"),
        )
        .annotate(
            quantity=Coalesce(Sum("quantity"), ZERO),
            revenue=Coalesce(Sum("taxable_value"), ZERO),
        )
    )
    recipes = load_recipes(tenant, {line["menu_item_id"] for line in grouped})

    items = sorted(
        (_row(line, recipes.get(line["menu_item_id"], DishRecipe())) for line in grouped),
        key=_sort_key,
    )
    costed = [r for r in items if r["cost_status"] == STATUS_OK]
    costed_revenue = sum((r["revenue"] for r in costed), ZERO)
    total_cost = sum((r["cost"] for r in costed), ZERO)
    total_profit = sum((r["profit"] for r in costed), ZERO)

    branch_payload = None
    if branch is not None:
        branch_payload = {"id": str(branch.id), "code": branch.code, "name": branch.name}

    return {
        "date_from": start_day.isoformat(),
        "date_to": end_day.isoformat(),
        "timezone": tenant.timezone or "Asia/Kolkata",
        "currency_code": tenant.currency_code or "INR",
        "branch": branch_payload,
        "branch_scope": "branch" if branch is not None else "all",
        "items": items,
        "totals": {
            "revenue": _money(sum((r["revenue"] for r in items), ZERO)),
            "costed_revenue": _money(costed_revenue),
            "cost": _money(total_cost),
            "profit": _money(total_profit),
            "margin_pct": _margin(total_profit, costed_revenue),
        },
    }


def _s(value) -> str | None:
    return None if value is None else str(value)


def serialize_item_profit_report(data: dict) -> dict:
    """Decimals → strings (money 2 places, quantity as stored, margin 1 place); null stays."""
    return {
        **data,
        "items": [
            {
                **row,
                "menu_item_id": str(row["menu_item_id"]),
                "variant_id": _s(row["variant_id"]),
                "quantity": str(row["quantity"]),
                **{k: _s(row[k]) for k in _MONEY_KEYS},
                "margin_pct": _s(row["margin_pct"]),
            }
            for row in data["items"]
        ],
        "totals": {k: _s(v) for k, v in data["totals"].items()},
    }
