"""Write-side inventory logic."""
from __future__ import annotations

import logging
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from django.db import transaction
from django.utils.text import slugify

from apps.catalog.models import MenuItem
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

logger = logging.getLogger(__name__)

STOCK_FEATURE = "inventory.stock"


def stock_tracking_on(tenant: Tenant) -> bool:
    """Recipes only gate and move stock while the Stock module is on (plan-modules.md)."""
    return tenant.has_feature(STOCK_FEATURE)


def _next_receive_number(tenant: Tenant) -> str:
    from django.db.models import Max

    agg = StockReceive.objects.for_tenant(tenant).aggregate(n=Max("number"))
    last = agg["n"]
    seq = 1
    if last and last.startswith("RCV-"):
        try:
            seq = int(last.split("-", 1)[1]) + 1
        except ValueError:
            seq = StockReceive.objects.for_tenant(tenant).count() + 1
    else:
        seq = StockReceive.objects.for_tenant(tenant).count() + 1
    return f"RCV-{seq:04d}"


@transaction.atomic
def create_supplier(
    *,
    tenant: Tenant,
    name: str,
    code: str = "",
    phone: str = "",
    email: str = "",
    gstin: str = "",
    address: str = "",
    contact_person: str = "",
    notes: str = "",
) -> Supplier:
    name = (name or "").strip()
    if not name:
        raise ValueError("Supplier name required")
    code = (code or "").strip().lower() or slugify(name)[:64] or "supplier"
    base = code
    n = 2
    while Supplier.objects.for_tenant(tenant).filter(code=code).exists():
        code = f"{base[:50]}-{n}"
        n += 1
    return Supplier.objects.create(
        tenant=tenant,
        name=name[:255],
        code=code[:64],
        phone=(phone or "").strip()[:32],
        email=(email or "").strip()[:254],
        gstin=(gstin or "").strip().upper()[:20],
        address=(address or "").strip()[:512],
        contact_person=(contact_person or "").strip()[:128],
        notes=(notes or "").strip()[:512],
        is_active=True,
    )


@transaction.atomic
def update_supplier(supplier: Supplier, **fields) -> Supplier:
    if "name" in fields and fields["name"] is not None:
        name = str(fields["name"]).strip()
        if not name:
            raise ValueError("Supplier name required")
        supplier.name = name[:255]
    if "code" in fields and fields["code"] is not None:
        code = str(fields["code"]).strip().lower() or slugify(supplier.name)[:64]
        clash = (
            Supplier.objects.for_tenant(supplier.tenant)
            .exclude(pk=supplier.pk)
            .filter(code=code)
            .exists()
        )
        if clash:
            raise ValueError(f"Supplier code '{code}' already used")
        supplier.code = code[:64]
    for key, maxlen in (
        ("phone", 32),
        ("email", 254),
        ("gstin", 20),
        ("address", 512),
        ("contact_person", 128),
        ("notes", 512),
    ):
        if key in fields and fields[key] is not None:
            val = str(fields[key]).strip()
            if key == "gstin":
                val = val.upper()
            setattr(supplier, key, val[:maxlen])
    if "is_active" in fields and fields["is_active"] is not None:
        supplier.is_active = bool(fields["is_active"])
    supplier.save()
    return supplier


def _next_po_number(tenant: Tenant) -> str:
    from django.db.models import Max

    agg = PurchaseOrder.objects.for_tenant(tenant).aggregate(n=Max("number"))
    last = agg["n"]
    seq = 1
    if last and last.startswith("PO-"):
        try:
            seq = int(last.split("-", 1)[1]) + 1
        except ValueError:
            seq = PurchaseOrder.objects.for_tenant(tenant).count() + 1
    else:
        seq = PurchaseOrder.objects.for_tenant(tenant).count() + 1
    return f"PO-{seq:04d}"


def _refresh_po_status(po: PurchaseOrder) -> PurchaseOrder:
    if po.status == PurchaseOrder.Status.CANCELLED:
        return po
    lines = list(po.lines.all())
    if not lines:
        return po
    any_recv = any(line.qty_received > 0 for line in lines)
    all_done = all(line.qty_received >= line.qty_ordered for line in lines)
    if all_done:
        po.status = PurchaseOrder.Status.RECEIVED
    elif any_recv:
        po.status = PurchaseOrder.Status.PARTIAL
    elif po.status not in (
        PurchaseOrder.Status.DRAFT,
        PurchaseOrder.Status.ORDERED,
    ):
        po.status = PurchaseOrder.Status.ORDERED
    po.save(update_fields=["status", "updated_at"])
    return po


@transaction.atomic
def create_purchase_order(
    *,
    tenant: Tenant,
    supplier: Supplier | None = None,
    supplier_id: UUID | str | None = None,
    lines: list[dict],
    branch: Branch | None = None,
    expected_at=None,
    notes: str = "",
    reference: str = "",
    created_by=None,
) -> PurchaseOrder:
    from apps.core.branch_services import ensure_default_branch

    if not lines:
        raise ValueError("At least one PO line required")
    branch = branch or ensure_default_branch(tenant=tenant)
    if supplier is None:
        if not supplier_id:
            raise ValueError("supplier_id required")
        try:
            supplier = Supplier.objects.for_tenant(tenant).get(pk=supplier_id)
        except Supplier.DoesNotExist as exc:
            raise ValueError("Supplier not found") from exc
    if supplier.tenant_id != tenant.id:
        raise ValueError("Supplier belongs to another tenant")

    po = PurchaseOrder.objects.create(
        tenant=tenant,
        branch=branch,
        supplier=supplier,
        number=_next_po_number(tenant),
        status=PurchaseOrder.Status.DRAFT,
        expected_at=expected_at,
        notes=(notes or "").strip()[:512],
        reference=(reference or "").strip()[:128],
        created_by=created_by,
    )

    seen: set[UUID] = set()
    for raw in lines:
        item = raw.get("stock_item")
        if item is None:
            item = StockItem.objects.for_tenant(tenant).get(pk=raw["stock_item_id"])
        if item.tenant_id != tenant.id:
            raise ValueError("Stock item belongs to another tenant")
        if item.branch_id and item.branch_id != branch.id:
            raise ValueError(f"Stock item {item.sku} belongs to another branch")
        if item.id in seen:
            raise ValueError(f"Duplicate stock item on PO: {item.sku}")
        seen.add(item.id)
        qty = Decimal(str(raw["qty_ordered"]))
        if qty <= 0:
            raise ValueError("qty_ordered must be > 0")
        unit_cost = raw.get("unit_cost", None)
        if unit_cost is not None and unit_cost != "":
            unit_cost = Decimal(str(unit_cost))
            if unit_cost < 0:
                raise ValueError("unit_cost must be ≥ 0")
        else:
            unit_cost = None
        PurchaseOrderLine.objects.create(
            tenant=tenant,
            purchase_order=po,
            stock_item=item,
            qty_ordered=qty,
            qty_received=Decimal("0"),
            unit_cost=unit_cost,
        )
    return po


@transaction.atomic
def mark_purchase_order_ordered(po: PurchaseOrder) -> PurchaseOrder:
    from django.utils import timezone

    if po.status != PurchaseOrder.Status.DRAFT:
        raise ValueError("Only draft POs can be marked ordered")
    if not po.lines.exists():
        raise ValueError("PO has no lines")
    po.status = PurchaseOrder.Status.ORDERED
    po.ordered_at = timezone.now()
    po.save(update_fields=["status", "ordered_at", "updated_at"])
    return po


@transaction.atomic
def cancel_purchase_order(po: PurchaseOrder) -> PurchaseOrder:
    if po.status not in (
        PurchaseOrder.Status.DRAFT,
        PurchaseOrder.Status.ORDERED,
    ):
        raise ValueError("Only draft or ordered POs can be cancelled")
    if po.lines.filter(qty_received__gt=0).exists():
        raise ValueError("Cannot cancel PO with received qty")
    po.status = PurchaseOrder.Status.CANCELLED
    po.save(update_fields=["status", "updated_at"])
    return po


@transaction.atomic
def create_stock_receive(
    *,
    tenant: Tenant,
    lines: list[dict],
    branch: Branch | None = None,
    supplier: Supplier | None = None,
    supplier_id: UUID | str | None = None,
    supplier_name: str = "",
    purchase_order: PurchaseOrder | None = None,
    purchase_order_id: UUID | str | None = None,
    reference: str = "",
    notes: str = "",
    received_at=None,
    created_by=None,
    request_id: str = "",
) -> StockReceive:
    """
    Post a multi-line purchase receive for one branch.

    Each line dict: stock_item (StockItem) | stock_item_id, qty, unit_cost? 
    """
    from apps.core.branch_services import ensure_default_branch
    from apps.inventory.models import StockReceiveLine
    from django.utils import timezone

    if not lines:
        raise ValueError("At least one receive line required")

    branch = branch or ensure_default_branch(tenant=tenant)
    when = received_at or timezone.now()

    if purchase_order is None and purchase_order_id:
        try:
            purchase_order = (
                PurchaseOrder.objects.for_tenant(tenant)
                .select_related("supplier", "branch")
                .prefetch_related("lines")
                .get(pk=purchase_order_id)
            )
        except PurchaseOrder.DoesNotExist as exc:
            raise ValueError("Purchase order not found") from exc

    if purchase_order is not None:
        if purchase_order.tenant_id != tenant.id:
            raise ValueError("Purchase order belongs to another tenant")
        if purchase_order.status not in (
            PurchaseOrder.Status.ORDERED,
            PurchaseOrder.Status.PARTIAL,
        ):
            raise ValueError("PO must be ordered or partial to receive against")
        if purchase_order.branch_id != branch.id:
            # Force receive onto PO branch
            branch = purchase_order.branch
        if supplier is None and not supplier_id:
            supplier = purchase_order.supplier

    if supplier is None and supplier_id:
        try:
            supplier = Supplier.objects.for_tenant(tenant).get(pk=supplier_id)
        except Supplier.DoesNotExist as exc:
            raise ValueError("Supplier not found") from exc
    if supplier is not None and supplier.tenant_id != tenant.id:
        raise ValueError("Supplier belongs to another tenant")

    snap = (supplier_name or "").strip()
    if supplier is not None and not snap:
        snap = supplier.name

    receive = StockReceive.objects.create(
        tenant=tenant,
        branch=branch,
        number=_next_receive_number(tenant),
        supplier=supplier,
        supplier_name=snap[:255],
        purchase_order=purchase_order,
        reference=(reference or "").strip()[:128],
        notes=(notes or "").strip()[:512],
        received_at=when,
        created_by=created_by,
    )

    reason_bits = [f"receive:{receive.number}"]
    if purchase_order is not None:
        reason_bits.append(purchase_order.number)
    if receive.supplier_name:
        reason_bits.append(receive.supplier_name)
    reason = " · ".join(reason_bits)[:255]

    po_lines_by_item: dict = {}
    if purchase_order is not None:
        po_lines_by_item = {
            line.stock_item_id: line for line in purchase_order.lines.all()
        }

    for raw in lines:
        item = raw.get("stock_item")
        if item is None:
            item_id = raw.get("stock_item_id")
            item = StockItem.objects.for_tenant(tenant).get(pk=item_id)
        if item.tenant_id != tenant.id:
            raise ValueError("Stock item belongs to another tenant")
        if item.branch_id and branch and item.branch_id != branch.id:
            raise ValueError(
                f"Stock item {item.sku} belongs to another branch"
            )
        qty = Decimal(str(raw["qty"]))
        if qty <= 0:
            raise ValueError("Receive qty must be > 0")

        po_line = None
        if purchase_order is not None:
            po_line = po_lines_by_item.get(item.id)
            if po_line is None:
                raise ValueError(
                    f"Stock item {item.sku} is not on {purchase_order.number}"
                )
            remaining = po_line.qty_ordered - po_line.qty_received
            if qty > remaining:
                raise ValueError(
                    f"Over-receive {item.sku}: qty {qty} > remaining {remaining}"
                )

        unit_cost = raw.get("unit_cost", None)
        if unit_cost is not None and unit_cost != "":
            unit_cost = Decimal(str(unit_cost))
            if unit_cost < 0:
                raise ValueError("unit_cost must be ≥ 0")
        else:
            unit_cost = None
            if po_line is not None and po_line.unit_cost is not None:
                unit_cost = po_line.unit_cost

        movement = apply_stock_movement(
            tenant=tenant,
            stock_item=item,
            kind=StockMovement.Kind.RECEIVE,
            qty_delta=qty,
            reason=reason,
            request_id=request_id,
            unit_cost=unit_cost,
        )
        StockReceiveLine.objects.create(
            tenant=tenant,
            receive=receive,
            stock_item=item,
            qty=qty,
            unit_cost=unit_cost,
            movement=movement,
        )
        if po_line is not None:
            po_line.qty_received = po_line.qty_received + qty
            po_line.save(update_fields=["qty_received", "updated_at"])

    if purchase_order is not None:
        _refresh_po_status(purchase_order)

    return receive


def _next_transfer_number(tenant: Tenant) -> str:
    from django.db.models import Max

    agg = StockTransfer.objects.for_tenant(tenant).aggregate(n=Max("number"))
    last = agg["n"]
    seq = 1
    if last and last.startswith("XFR-"):
        try:
            seq = int(last.split("-", 1)[1]) + 1
        except ValueError:
            seq = StockTransfer.objects.for_tenant(tenant).count() + 1
    else:
        seq = StockTransfer.objects.for_tenant(tenant).count() + 1
    return f"XFR-{seq:04d}"


def _ensure_dest_stock_item(
    *, tenant: Tenant, source: StockItem, to_branch: Branch
) -> StockItem:
    existing = (
        StockItem.objects.for_tenant(tenant)
        .filter(branch=to_branch, sku=source.sku, is_active=True)
        .first()
    )
    if existing:
        return existing
    inactive = (
        StockItem.objects.for_tenant(tenant)
        .filter(branch=to_branch, sku=source.sku)
        .first()
    )
    if inactive:
        inactive.is_active = True
        inactive.save(update_fields=["is_active", "updated_at"])
        return inactive
    return StockItem.objects.create(
        tenant=tenant,
        branch=to_branch,
        name=source.name,
        sku=source.sku,
        unit=source.unit,
        qty_on_hand=Decimal("0"),
        reorder_level=source.reorder_level,
        cost_per_unit=source.cost_per_unit,
        currency_code=source.currency_code,
        is_active=True,
    )


@transaction.atomic
def create_stock_transfer(
    *,
    tenant: Tenant,
    from_branch: Branch,
    to_branch: Branch,
    lines: list[dict],
    notes: str = "",
    transferred_at=None,
    created_by=None,
    request_id: str = "",
) -> StockTransfer:
    """Move qty from from_branch items to matching SKU on to_branch."""
    from django.utils import timezone

    from apps.inventory.models import StockTransferLine

    if from_branch.tenant_id != tenant.id or to_branch.tenant_id != tenant.id:
        raise ValueError("Branch tenant mismatch")
    if not from_branch.is_active or not to_branch.is_active:
        raise ValueError("Both branches must be active")
    if from_branch.id == to_branch.id:
        raise ValueError("from_branch and to_branch must differ")
    if not lines:
        raise ValueError("At least one transfer line required")

    when = transferred_at or timezone.now()
    transfer = StockTransfer.objects.create(
        tenant=tenant,
        from_branch=from_branch,
        to_branch=to_branch,
        number=_next_transfer_number(tenant),
        notes=(notes or "").strip()[:512],
        transferred_at=when,
        created_by=created_by,
    )

    reason_out = f"transfer:{transfer.number} → {to_branch.code}"[:255]
    reason_in = f"transfer:{transfer.number} ← {from_branch.code}"[:255]

    for raw in lines:
        item = raw.get("stock_item")
        if item is None:
            item = StockItem.objects.for_tenant(tenant).get(pk=raw["stock_item_id"])
        if item.tenant_id != tenant.id:
            raise ValueError("Stock item belongs to another tenant")
        if item.branch_id != from_branch.id:
            raise ValueError(
                f"Stock item {item.sku} is not on source branch {from_branch.code}"
            )
        qty = Decimal(str(raw["qty"]))
        if qty <= 0:
            raise ValueError("Transfer qty must be > 0")

        dest = _ensure_dest_stock_item(
            tenant=tenant, source=item, to_branch=to_branch
        )
        out_mov = apply_stock_movement(
            tenant=tenant,
            stock_item=item,
            kind=StockMovement.Kind.TRANSFER_OUT,
            qty_delta=-qty,
            reason=reason_out,
            request_id=request_id,
        )
        in_mov = apply_stock_movement(
            tenant=tenant,
            stock_item=dest,
            kind=StockMovement.Kind.TRANSFER_IN,
            qty_delta=qty,
            reason=reason_in,
            request_id=request_id,
        )
        StockTransferLine.objects.create(
            tenant=tenant,
            transfer=transfer,
            from_stock_item=item,
            to_stock_item=dest,
            qty=qty,
            out_movement=out_mov,
            in_movement=in_mov,
        )

    return transfer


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
    branch: Branch | None = None,
) -> StockItem:
    from apps.core.branch_services import ensure_default_branch

    branch = branch or ensure_default_branch(tenant=tenant)
    base = slugify(sku or name) or "stock"
    candidate = base
    n = 2
    while StockItem.objects.filter(tenant=tenant, branch=branch, sku=candidate).exists():
        candidate = f"{base}-{n}"
        n += 1
    return StockItem.objects.create(
        tenant=tenant,
        branch=branch,
        name=name,
        sku=candidate,
        unit=unit,
        qty_on_hand=qty_on_hand,
        reorder_level=reorder_level,
        cost_per_unit=cost_per_unit,
        currency_code=currency_code or tenant.currency_code,
    )


def update_stock_item(item: StockItem, **fields) -> StockItem:
    if "name" in fields and fields["name"] is not None:
        name = str(fields["name"]).strip()
        if not name:
            raise ValueError("Stock item name required")
        item.name = name[:255]
    if "unit" in fields and fields["unit"] is not None:
        unit = str(fields["unit"]).strip()
        if not unit:
            raise ValueError("Unit required")
        item.unit = unit[:16]
    if "reorder_level" in fields and fields["reorder_level"] is not None:
        item.reorder_level = Decimal(str(fields["reorder_level"]))
        if item.reorder_level < 0:
            raise ValueError("reorder_level must be ≥ 0")
    if "cost_per_unit" in fields:
        cost = fields["cost_per_unit"]
        if cost is None or cost == "":
            item.cost_per_unit = None
        else:
            item.cost_per_unit = Decimal(str(cost))
            if item.cost_per_unit < 0:
                raise ValueError("cost_per_unit must be ≥ 0")
    if "is_active" in fields and fields["is_active"] is not None:
        item.is_active = bool(fields["is_active"])
    item.save()
    return item


def deactivate_stock_item(item: StockItem) -> StockItem:
    item.is_active = False
    item.save(update_fields=["is_active", "updated_at"])
    return item


@transaction.atomic
def apply_stock_movement(
    *,
    tenant: Tenant,
    stock_item: StockItem,
    kind: str,
    qty_delta: Decimal,
    reason: str = "",
    request_id: str = "",
    waste_category: str = "",
    unit_cost: Decimal | None = None,
) -> StockMovement:
    if stock_item.tenant_id != tenant.id:
        raise ValueError("Stock item belongs to another tenant")
    item = StockItem.objects.select_for_update().get(pk=stock_item.pk)
    new_qty = item.qty_on_hand + qty_delta
    if new_qty < 0:
        raise ValueError("Insufficient stock")
    item.qty_on_hand = new_qty
    update_fields = ["qty_on_hand", "updated_at"]
    if unit_cost is not None:
        item.cost_per_unit = unit_cost
        update_fields.append("cost_per_unit")
    item.save(update_fields=update_fields)
    return StockMovement.objects.create(
        tenant=tenant,
        stock_item=item,
        kind=kind,
        qty_delta=qty_delta,
        qty_after=new_qty,
        reason=reason,
        waste_category=waste_category or "",
        request_id=request_id or "",
    )


@transaction.atomic
def log_waste(
    *,
    tenant: Tenant,
    stock_item: StockItem,
    qty: Decimal,
    category: str,
    notes: str = "",
    request_id: str = "",
) -> StockMovement:
    """Positive qty removed as waste; category required."""
    if stock_item.tenant_id != tenant.id:
        raise ValueError("Stock item belongs to another tenant")
    if qty <= 0:
        raise ValueError("Waste qty must be > 0")
    if category not in StockMovement.WasteCategory.values:
        raise ValueError(
            f"category must be one of {list(StockMovement.WasteCategory.values)}"
        )
    notes = (notes or "").strip()
    reason = notes or StockMovement.WasteCategory(category).label
    return apply_stock_movement(
        tenant=tenant,
        stock_item=stock_item,
        kind=StockMovement.Kind.WASTE,
        qty_delta=-qty,
        reason=reason[:255],
        waste_category=category,
        request_id=request_id,
    )


def waste_estimated_cost(*, movement: StockMovement) -> Decimal:
    """abs(qty) × cost_per_unit; 0 if no cost set."""
    unit = movement.stock_item.cost_per_unit
    if unit is None:
        return Decimal("0.00")
    return (abs(movement.qty_delta) * unit).quantize(Decimal("0.01"))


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


def _recipe_line(stock_item: StockItem, qty: Decimal) -> dict:
    return {"name": stock_item.name, "qty": str(qty), "unit": stock_item.unit}


def recipe_lines(tenant: Tenant, menu_item: MenuItem) -> list[dict]:
    """``[{name, qty, unit}]`` of one dish's recipe, stock name order (audit payloads)."""
    rows = (
        RecipeComponent.objects.for_tenant(tenant)
        .filter(menu_item=menu_item)
        .select_related("stock_item")
        .order_by("stock_item__name", "stock_item_id")
    )
    return [_recipe_line(c.stock_item, c.qty_per_sale) for c in rows]


@transaction.atomic
def save_recipe(
    *,
    tenant: Tenant,
    menu_item: MenuItem,
    components: list[tuple[StockItem, Decimal]],
) -> dict:
    """
    Replace one dish's whole recipe (inventory.md § Recipe per dish): a listed stock item is
    added or gets its new quantity, a linked one left out is unlinked. Returns ``{added,
    removed, updated, lines}`` for the audit row; added / removed / updated are all empty when
    nothing changed.
    """
    if menu_item.tenant_id != tenant.id:
        raise ValueError("Tenant mismatch")
    if not components:
        raise ValueError("Add at least one ingredient")
    seen: set = set()
    for stock_item, _qty in components:
        if stock_item.tenant_id != tenant.id:
            raise ValueError("Tenant mismatch")
        if stock_item.pk in seen:
            raise ValueError(f"{stock_item.name} is in the recipe twice")
        seen.add(stock_item.pk)

    # Two saves of one dish run one after the other.
    MenuItem.objects.select_for_update().filter(pk=menu_item.pk).first()
    current = {
        c.stock_item_id: c
        for c in RecipeComponent.objects.for_tenant(tenant)
        .filter(menu_item=menu_item)
        .select_related("stock_item")
    }
    added: list[dict] = []
    updated: list[dict] = []
    for stock_item, qty in components:
        old = current.pop(stock_item.pk, None)
        if old is None:
            if not stock_item.is_active:
                raise ValueError(f"{stock_item.name} was removed from stock")
            RecipeComponent.objects.create(
                tenant=tenant, menu_item=menu_item, stock_item=stock_item, qty_per_sale=qty
            )
            added.append(_recipe_line(stock_item, qty))
        elif old.qty_per_sale != qty:
            updated.append({
                "name": stock_item.name,
                "before": str(old.qty_per_sale),
                "after": str(qty),
                "unit": stock_item.unit,
            })
            old.qty_per_sale = qty
            old.save(update_fields=["qty_per_sale", "updated_at"])
    removed = [_recipe_line(c.stock_item, c.qty_per_sale) for c in current.values()]
    if current:
        RecipeComponent.objects.filter(pk__in=[c.pk for c in current.values()]).delete()
    return {
        "added": added,
        "removed": sorted(removed, key=lambda ln: ln["name"]),
        "updated": updated,
        "lines": recipe_lines(tenant, menu_item),
    }


@transaction.atomic
def delete_recipe(*, tenant: Tenant, menu_item: MenuItem) -> list[dict]:
    """Unlink every ingredient of one dish; returns the removed ``[{name, qty, unit}]``."""
    if menu_item.tenant_id != tenant.id:
        raise ValueError("Tenant mismatch")
    lines = recipe_lines(tenant, menu_item)
    RecipeComponent.objects.for_tenant(tenant).filter(menu_item=menu_item).delete()
    return lines


_ONE = Decimal("1")
_QTY_PLACES = Decimal("0.001")  # StockItem.qty_on_hand / StockMovement.qty_delta scale


def recipe_share(variant) -> Decimal:
    """Part of the item's recipe one unit of ``variant`` uses (``MenuItemVariant.recipe_share``,
    inventory.md § RecipeComponent); 1 for the base item (no size)."""
    if variant is None:
        return _ONE
    return Decimal(variant.recipe_share)


def recipe_qty(qty_per_sale: Decimal, share: Decimal, quantity: Decimal) -> Decimal:
    """Stock used by ``quantity`` sold: ``qty_per_sale × share × quantity`` at the stock
    scale (3 dp, half up — what Postgres would store anyway)."""
    return (qty_per_sale * share * quantity).quantize(_QTY_PLACES, rounding=ROUND_HALF_UP)


def recipe_requirements(
    *, tenant: Tenant, menu_item: MenuItem, quantity: Decimal, variant=None
) -> dict[UUID, Decimal]:
    """stock_item_id → qty needed for this menu qty (``variant``: its recipe share)."""
    need: dict[UUID, Decimal] = {}
    share = recipe_share(variant)
    components = RecipeComponent.objects.for_tenant(tenant).filter(menu_item=menu_item)
    for comp in components:
        need[comp.stock_item_id] = need.get(comp.stock_item_id, Decimal("0")) + recipe_qty(
            comp.qty_per_sale, share, quantity
        )
    return need


def reserved_stock_qty(
    *,
    tenant: Tenant,
    stock_item_id: UUID,
    exclude_order_line_ids: set[UUID] | None = None,
) -> Decimal:
    """
    Qty held by tickets not yet stock-deducted.

    Counts non-void lines on non-cancelled orders whose invoice is missing or still
    open. Closed invoices already reduced qty_on_hand.
    """
    from apps.billing.models import Invoice
    from apps.orders.models import Order, OrderLine

    exclude_order_line_ids = exclude_order_line_ids or set()
    reserved = Decimal("0")

    lines = (
        OrderLine.objects.for_tenant(tenant)
        .exclude(status=OrderLine.Status.VOID)
        .exclude(pk__in=exclude_order_line_ids)
        # merged orders keep only void lines (table-moves.md); listed for clarity
        .exclude(order__status__in=(Order.Status.CANCELLED, Order.Status.MERGED))
        .select_related("order", "order__invoice", "variant")
    )
    for line in lines:
        inv = line.order.invoice
        if inv is not None and inv.status == Invoice.Status.CLOSED:
            continue
        comps = RecipeComponent.objects.for_tenant(tenant).filter(
            menu_item_id=line.menu_item_id, stock_item_id=stock_item_id
        )
        for comp in comps:
            reserved += recipe_qty(comp.qty_per_sale, recipe_share(line.variant), line.quantity)

    # Quick-bill path: open invoice lines with no linked order
    from apps.billing.models import InvoiceLine
    from apps.orders.models import Order as OrderModel

    ordered_invoice_ids = set(
        OrderModel.objects.for_tenant(tenant)
        .exclude(invoice_id=None)
        .values_list("invoice_id", flat=True)
    )
    ilines = (
        InvoiceLine.objects.for_tenant(tenant)
        .filter(invoice__status=Invoice.Status.OPEN)
        .exclude(invoice_id__in=ordered_invoice_ids)
        .select_related("variant")
    )
    for iline in ilines:
        comps = RecipeComponent.objects.for_tenant(tenant).filter(
            menu_item_id=iline.menu_item_id, stock_item_id=stock_item_id
        )
        for comp in comps:
            reserved += recipe_qty(comp.qty_per_sale, recipe_share(iline.variant), iline.quantity)

    return reserved


def available_stock_qty(*, tenant: Tenant, stock_item: StockItem) -> Decimal:
    reserved = reserved_stock_qty(tenant=tenant, stock_item_id=stock_item.id)
    return stock_item.qty_on_hand - reserved


def assert_menu_qty_available(
    *,
    tenant: Tenant,
    menu_item: MenuItem,
    quantity: Decimal,
    exclude_order_line_ids: set[UUID] | None = None,
    variant=None,
) -> None:
    """
    Block oversell: on_hand minus reserved must cover recipe needs (``variant``: the size's
    recipe share). Items with no recipe, or any item while the Stock module is off, are not
    stock-gated.
    """
    if menu_item.tenant_id != tenant.id:
        raise ValueError("Menu item belongs to another tenant")
    if not stock_tracking_on(tenant):
        return
    needs = recipe_requirements(
        tenant=tenant, menu_item=menu_item, quantity=quantity, variant=variant
    )
    if not needs:
        return

    for stock_item_id, need in needs.items():
        item = StockItem.objects.for_tenant(tenant).get(pk=stock_item_id)
        reserved = reserved_stock_qty(
            tenant=tenant,
            stock_item_id=stock_item_id,
            exclude_order_line_ids=exclude_order_line_ids,
        )
        available = item.qty_on_hand - reserved
        if need > available:
            raise ValueError(
                f"Insufficient stock for {item.name} "
                f"(need {need} {item.unit}, available {available} {item.unit})"
            )


def _check_variant(menu_item: MenuItem, variant) -> None:
    if variant is not None and variant.item_id != menu_item.id:
        raise ValueError("Variant does not belong to menu item")


def _sale_label(menu_item: MenuItem, variant, quantity: Decimal) -> str:
    size = f"/{variant.name}" if variant is not None else ""
    return f"{menu_item.slug}{size}×{quantity}"


@transaction.atomic
def deduct_for_menu_sale(
    *,
    tenant: Tenant,
    menu_item: MenuItem,
    quantity: Decimal = Decimal("1"),
    request_id: str = "",
    variant=None,
) -> list[StockMovement]:
    """Called by Billing on invoice close. Deducts ``qty_per_sale × recipe_share × quantity``
    per component from qty_on_hand (share 1 without a size; no-op while Stock is off)."""
    if menu_item.tenant_id != tenant.id:
        raise ValueError("Menu item belongs to another tenant")
    _check_variant(menu_item, variant)
    if not stock_tracking_on(tenant):
        return []
    share = recipe_share(variant)
    movements: list[StockMovement] = []
    components = RecipeComponent.objects.for_tenant(tenant).filter(menu_item=menu_item)
    for comp in components.select_related("stock_item"):
        delta = -recipe_qty(comp.qty_per_sale, share, quantity)
        movements.append(
            apply_stock_movement(
                tenant=tenant,
                stock_item=comp.stock_item,
                kind=StockMovement.Kind.SALE_DEDUCT,
                qty_delta=delta,
                reason=f"sale:{_sale_label(menu_item, variant, quantity)}"[:255],
                request_id=request_id,
            )
        )
    return movements


def notify_low_stock_stub(
    *,
    tenant: Tenant,
    branch: Branch | None = None,
) -> dict:
    """Email stub — logs payload only (no SMTP). See low-stock-alerts.md."""
    from apps.inventory.selectors import low_stock_summary

    summary = low_stock_summary(tenant, branch=branch)
    count = summary["count"]
    names = summary["sample_names"]
    shop = tenant.name or tenant.slug
    subject = f"[MeelMate] Low stock · {shop} ({count})"
    if count == 0:
        body = f"No low-stock items for {shop}."
    else:
        lines = [
            f"{count} item(s) at or below reorder level for {shop}:",
            "",
        ]
        for item in summary["items"][:10]:
            lines.append(
                f"- {item.name}: {item.qty_on_hand} {item.unit} "
                f"(reorder {item.reorder_level})"
            )
        if count > 10:
            lines.append(f"… and {count - 10} more")
        lines.extend(["", "Open Admin → Inventory to restock."])
        body = "\n".join(lines)

    logger.info(
        "low_stock_notify_stub tenant=%s count=%s subject=%s",
        tenant.slug,
        count,
        subject,
    )
    preview = body if len(body) <= 280 else body[:277] + "..."
    return {
        "queued": False,
        "channel": "log",
        "count": count,
        "sample_names": names,
        "subject": subject,
        "body_preview": preview,
    }


@transaction.atomic
def restock_for_menu_return(
    *,
    tenant: Tenant,
    menu_item: MenuItem,
    quantity: Decimal,
    reason: str = "",
    request_id: str = "",
    variant=None,
) -> list[StockMovement]:
    """Reverse ``deduct_for_menu_sale`` for returned items (credit note with restock), with
    the same size share. No-op while Stock is off, matching the sale side."""
    if menu_item.tenant_id != tenant.id:
        raise ValueError("Menu item belongs to another tenant")
    _check_variant(menu_item, variant)
    if not stock_tracking_on(tenant):
        return []
    share = recipe_share(variant)
    movements: list[StockMovement] = []
    components = RecipeComponent.objects.for_tenant(tenant).filter(menu_item=menu_item)
    for comp in components.select_related("stock_item"):
        movements.append(
            apply_stock_movement(
                tenant=tenant,
                stock_item=comp.stock_item,
                kind=StockMovement.Kind.ADJUST,
                qty_delta=recipe_qty(comp.qty_per_sale, share, quantity),
                reason=(reason or f"return:{_sale_label(menu_item, variant, quantity)}")[:255],
                request_id=request_id,
            )
        )
    return movements
