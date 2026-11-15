from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID

from django.db.models import F
from django.utils import timezone

from apps.core.branch_services import scope_to_branch
from apps.core.models import Branch, Tenant
from apps.inventory.models import (
    PurchaseOrder,
    PurchaseOrderLine,
    RecipeComponent,
    StockItem,
    StockMovement,
    StockReceive,
    StockTransfer,
    Supplier,
)
from apps.inventory.services import waste_estimated_cost


def list_stock_items(
    tenant: Tenant, *, active_only: bool = True, branch: Branch | None = None
):
    qs = StockItem.objects.for_tenant(tenant)
    qs = scope_to_branch(qs, branch)
    if active_only:
        qs = qs.filter(is_active=True)
    return qs


def get_stock_item(
    tenant: Tenant, item_id: UUID | str, *, branch: Branch | None = None
) -> StockItem:
    qs = StockItem.objects.for_tenant(tenant)
    qs = scope_to_branch(qs, branch)
    return qs.get(pk=item_id)


def list_low_stock(tenant: Tenant, *, branch: Branch | None = None):
    qs = (
        StockItem.objects.for_tenant(tenant)
        .filter(is_active=True)
        .filter(qty_on_hand__lte=F("reorder_level"))
    )
    return scope_to_branch(qs, branch)


def low_stock_summary(
    tenant: Tenant,
    *,
    branch: Branch | None = None,
    limit: int = 20,
    sample: int = 5,
) -> dict:
    """Banner / report snapshot — docs/v2/types/low-stock-alerts.md."""
    qs = list_low_stock(tenant, branch=branch).order_by("name")
    count = qs.count()
    limit = max(1, min(int(limit or 20), 50))
    sample = max(0, min(int(sample or 5), 10))
    items = list(qs[:limit])
    return {
        "count": count,
        "items": items,
        "sample_names": [i.name for i in items[:sample]],
    }


def list_movements(
    tenant: Tenant,
    *,
    stock_item_id: UUID | str | None = None,
    kind: str | None = None,
    limit: int | None = 100,
):
    """Newest first. ``limit=None`` → unsliced queryset (views paginate, api-envelope.md)."""
    qs = (
        StockMovement.objects.for_tenant(tenant)
        .select_related("stock_item")
        .order_by("-created_at")
    )
    if stock_item_id:
        qs = qs.filter(stock_item_id=stock_item_id)
    if kind:
        qs = qs.filter(kind=kind)
    if limit is None:
        return qs
    limit = max(1, min(int(limit or 100), 200))
    return qs[:limit]


def list_recipe_components(tenant: Tenant, *, menu_item_id: UUID | str | None = None):
    qs = RecipeComponent.objects.for_tenant(tenant).select_related(
        "menu_item", "stock_item"
    )
    if menu_item_id:
        qs = qs.filter(menu_item_id=menu_item_id)
    return qs


def recipe_cost_components(tenant: Tenant, menu_item_ids) -> dict:
    """``{menu_item_id: [(qty_per_sale, stock name, cost_per_unit | None)]}`` for the given
    items (stock name order) — one query; item profit costing (reporting.md § Item profit)."""
    out: dict = {}
    rows = (
        RecipeComponent.objects.for_tenant(tenant)
        .filter(menu_item_id__in=list(menu_item_ids))
        .order_by("stock_item__name", "stock_item_id")
        .values_list(
            "menu_item_id", "qty_per_sale", "stock_item__name", "stock_item__cost_per_unit"
        )
    )
    for menu_item_id, qty, name, cost in rows:
        out.setdefault(menu_item_id, []).append((qty, name, cost))
    return out


def _day_bounds(tenant: Tenant, day: date):
    """Half-open window of one business day in the shop's time zone (business-day.md); was the
    server's time zone at midnight."""
    from apps.core.business_day import day_window

    return day_window(tenant, day)


def list_waste(
    tenant: Tenant,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
    category: str | None = None,
    stock_item_id: UUID | str | None = None,
    limit: int | None = 100,
):
    qs = (
        StockMovement.objects.for_tenant(tenant)
        .filter(kind=StockMovement.Kind.WASTE)
        .select_related("stock_item")
        .order_by("-created_at")
    )
    if from_date:
        start, _ = _day_bounds(tenant, from_date)
        qs = qs.filter(created_at__gte=start)
    if to_date:
        _, end = _day_bounds(tenant, to_date)
        qs = qs.filter(created_at__lt=end)
    if category:
        qs = qs.filter(waste_category=category)
    if stock_item_id:
        qs = qs.filter(stock_item_id=stock_item_id)
    if limit is None:
        return qs
    limit = max(1, min(int(limit or 100), 200))
    return qs[:limit]


def waste_summary(movements) -> dict:
    total = Decimal("0.00")
    by_cat: dict[str, Decimal] = {}
    currency = "INR"
    rows = list(movements)
    for m in rows:
        cost = waste_estimated_cost(movement=m)
        total += cost
        key = m.waste_category or "other"
        by_cat[key] = by_cat.get(key, Decimal("0.00")) + cost
        currency = m.stock_item.currency_code or currency
    return {
        "count": len(rows),
        "total_cost": str(total.quantize(Decimal("0.01"))),
        "currency_code": currency,
        "by_category": {k: str(v.quantize(Decimal("0.01"))) for k, v in by_cat.items()},
    }


def list_receives(
    tenant: Tenant,
    *,
    branch: Branch | None = None,
    limit: int | None = 50,
):
    qs = (
        StockReceive.objects.for_tenant(tenant)
        .select_related("branch", "supplier", "purchase_order")
        .prefetch_related("lines__stock_item")
        .order_by("-received_at", "-created_at")
    )
    qs = scope_to_branch(qs, branch)
    if limit is None:
        return qs
    limit = max(1, min(int(limit or 50), 200))
    return qs[:limit]


def get_receive(tenant: Tenant, receive_id: UUID | str):
    return (
        StockReceive.objects.for_tenant(tenant)
        .select_related("branch", "supplier", "purchase_order")
        .prefetch_related("lines__stock_item", "lines__movement")
        .get(pk=receive_id)
    )


def list_suppliers(tenant: Tenant, *, active_only: bool | None = True):
    qs = Supplier.objects.for_tenant(tenant).order_by("name")
    if active_only is True:
        qs = qs.filter(is_active=True)
    elif active_only is False:
        qs = qs.filter(is_active=False)
    return qs


def get_supplier(tenant: Tenant, supplier_id: UUID | str):
    return Supplier.objects.for_tenant(tenant).get(pk=supplier_id)


def list_purchase_orders(
    tenant: Tenant,
    *,
    branch: Branch | None = None,
    status: str | None = None,
    limit: int | None = 50,
):
    qs = (
        PurchaseOrder.objects.for_tenant(tenant)
        .select_related("branch", "supplier")
        .prefetch_related("lines__stock_item")
        .order_by("-created_at")
    )
    qs = scope_to_branch(qs, branch)
    if status:
        statuses = [s.strip() for s in status.split(",") if s.strip()]
        if len(statuses) == 1:
            qs = qs.filter(status=statuses[0])
        elif statuses:
            qs = qs.filter(status__in=statuses)
    if limit is None:
        return qs
    limit = max(1, min(int(limit or 50), 200))
    return qs[:limit]


def get_purchase_order(tenant: Tenant, po_id: UUID | str):
    return (
        PurchaseOrder.objects.for_tenant(tenant)
        .select_related("branch", "supplier")
        .prefetch_related("lines__stock_item")
        .get(pk=po_id)
    )


def list_transfers(
    tenant: Tenant,
    *,
    branch: Branch | None = None,
    scope_all: bool = False,
    limit: int | None = 50,
):
    from django.db.models import Q

    qs = (
        StockTransfer.objects.for_tenant(tenant)
        .select_related("from_branch", "to_branch")
        .prefetch_related(
            "lines__from_stock_item",
            "lines__to_stock_item",
        )
        .order_by("-transferred_at", "-created_at")
    )
    if not scope_all and branch is not None:
        qs = qs.filter(Q(from_branch=branch) | Q(to_branch=branch))
    if limit is None:
        return qs
    limit = max(1, min(int(limit or 50), 200))
    return qs[:limit]


def get_transfer(tenant: Tenant, transfer_id: UUID | str):
    return (
        StockTransfer.objects.for_tenant(tenant)
        .select_related("from_branch", "to_branch")
        .prefetch_related(
            "lines__from_stock_item",
            "lines__to_stock_item",
            "lines__out_movement",
            "lines__in_movement",
        )
        .get(pk=transfer_id)
    )
