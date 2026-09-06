"""Write-side inventory logic."""
from __future__ import annotations

from decimal import Decimal

from django.db import transaction
from django.utils.text import slugify

from apps.catalog.models import MenuItem
from apps.core.models import Tenant
from apps.inventory.models import RecipeComponent, StockItem, StockMovement


def create_stock_item(
    *,
    tenant: Tenant,
    name: str,
    unit: str = "pcs",
    sku: str | None = None,
    qty_on_hand: Decimal = Decimal("0"),
    reorder_level: Decimal = Decimal("0"),
    cost_per_unit: Decimal | None = None,
    currency_code: str | None = None,
) -> StockItem:
    base = slugify(sku or name) or "stock"
    candidate = base
    n = 2
    while StockItem.objects.filter(tenant=tenant, sku=candidate).exists():
        candidate = f"{base}-{n}"
        n += 1
    return StockItem.objects.create(
        tenant=tenant,
        name=name,
        sku=candidate,
        unit=unit,
        qty_on_hand=qty_on_hand,
        reorder_level=reorder_level,
        cost_per_unit=cost_per_unit,
        currency_code=currency_code or tenant.currency_code,
    )


@transaction.atomic
def apply_stock_movement(
    *,
    tenant: Tenant,
    stock_item: StockItem,
    kind: str,
    qty_delta: Decimal,
    reason: str = "",
    request_id: str = "",
) -> StockMovement:
    if stock_item.tenant_id != tenant.id:
        raise ValueError("Stock item belongs to another tenant")
    item = StockItem.objects.select_for_update().get(pk=stock_item.pk)
    new_qty = item.qty_on_hand + qty_delta
    if new_qty < 0:
        raise ValueError("Insufficient stock")
    item.qty_on_hand = new_qty
    item.save(update_fields=["qty_on_hand", "updated_at"])
    return StockMovement.objects.create(
        tenant=tenant,
        stock_item=item,
        kind=kind,
        qty_delta=qty_delta,
        qty_after=new_qty,
        reason=reason,
        request_id=request_id or "",
    )


def link_recipe_component(
    *,
    tenant: Tenant,
    menu_item: MenuItem,
    stock_item: StockItem,
    qty_per_sale: Decimal,
) -> RecipeComponent:
    if menu_item.tenant_id != tenant.id or stock_item.tenant_id != tenant.id:
        raise ValueError("Tenant mismatch")
    obj, _ = RecipeComponent.objects.update_or_create(
        tenant=tenant,
        menu_item=menu_item,
        stock_item=stock_item,
        defaults={"qty_per_sale": qty_per_sale},
    )
    return obj


@transaction.atomic
def deduct_for_menu_sale(
    *,
    tenant: Tenant,
    menu_item: MenuItem,
    quantity: Decimal = Decimal("1"),
    request_id: str = "",
) -> list[StockMovement]:
    """
    Called by Billing later. Deducts recipe stock × quantity.
    Conflicts / oversell: raises ValueError — POS sync can flag for manager.
    """
    if menu_item.tenant_id != tenant.id:
        raise ValueError("Menu item belongs to another tenant")
    movements: list[StockMovement] = []
    components = RecipeComponent.objects.for_tenant(tenant).filter(menu_item=menu_item)
    for comp in components.select_related("stock_item"):
        delta = -(comp.qty_per_sale * quantity)
        movements.append(
            apply_stock_movement(
                tenant=tenant,
                stock_item=comp.stock_item,
                kind=StockMovement.Kind.SALE_DEDUCT,
                qty_delta=delta,
                reason=f"sale:{menu_item.slug}×{quantity}",
                request_id=request_id,
            )
        )
    return movements
