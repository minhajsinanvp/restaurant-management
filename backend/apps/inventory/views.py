from __future__ import annotations

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.audit.services import audit_request
from apps.catalog.models import MenuItem
from apps.core.exceptions import envelope, error_envelope
from apps.core.models import User
from apps.inventory import selectors
from apps.inventory.models import (
    PurchaseOrder,
    RecipeComponent,
    StockItem,
    StockMovement,
    StockReceive,
    StockTransfer,
    Supplier,
)
from apps.inventory.serializers import (
    PurchaseOrderCreateSerializer,
    PurchaseOrderSerializer,
    RecipeComponentCreateSerializer,
    RecipeComponentSerializer,
    RecipeSaveSerializer,
    StockAdjustSerializer,
    StockItemCreateSerializer,
    StockItemSerializer,
    StockItemUpdateSerializer,
    StockMovementSerializer,
    StockReceiveCreateSerializer,
    StockReceiveSerializer,
    StockTransferCreateSerializer,
    StockTransferSerializer,
    SupplierCreateSerializer,
    SupplierSerializer,
    SupplierUpdateSerializer,
    WasteLogCreateSerializer,
    WasteLogSerializer,
)
from apps.inventory.services import (
    apply_stock_movement,
    cancel_purchase_order,
    create_purchase_order,
    create_stock_item,
    create_stock_receive,
    create_stock_transfer,
    create_supplier,
    deactivate_stock_item,
    delete_recipe,
    link_recipe_component,
    log_waste,
    mark_purchase_order_ordered,
    notify_low_stock_stub,
    recipe_lines,
    save_recipe,
    update_stock_item,
    update_supplier,
)
from apps.core.pagination import PaginationError, paginate
from apps.core.permissions import tenant_permission
from apps.core.roles import Cap


def _require_tenant(request):
    tenant = getattr(request, "tenant", None)
    if tenant is None:
        return None, Response(
            error_envelope(
                code="tenant_required",
                message="X-Tenant-Slug header required",
                request_id=getattr(request, "request_id", None),
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return tenant, None


def _page(qs, request, rid, *, cap):
    """(rows, meta, error_response) — opt-in ?limit=&offset= with a server cap (api-envelope.md)."""
    try:
        rows, meta = paginate(qs, request.query_params, cap=cap)
    except PaginationError as exc:
        return None, None, Response(
            error_envelope(code="validation_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return rows, meta, None


@api_view(["GET", "POST"])
@permission_classes([tenant_permission(read=Cap.INVENTORY_READ, write=Cap.INVENTORY_WRITE)])
def stock_items(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)

    if request.method == "GET":
        branch = getattr(request, "branch", None)
        branch_param = (request.query_params.get("branch") or "").strip()
        if branch_param:
            from uuid import UUID

            from apps.core.branch_services import get_branch_for_tenant

            try:
                branch = get_branch_for_tenant(tenant, branch_id=UUID(branch_param))
            except ValueError:
                branch = get_branch_for_tenant(tenant, branch_code=branch_param)
            if branch is None:
                return Response(
                    error_envelope(
                        code="validation_error",
                        message="Unknown or inactive branch",
                        request_id=rid,
                    ),
                    status=status.HTTP_400_BAD_REQUEST,
                )
        qs = selectors.list_stock_items(tenant, branch=branch)
        return Response(
            envelope(data=StockItemSerializer(qs, many=True).data, request_id=rid)
        )

    if not request.user or not request.user.is_authenticated:
        return Response(
            error_envelope(
                code="auth_required",
                message="Authentication required",
                request_id=rid,
            ),
            status=status.HTTP_401_UNAUTHORIZED,
        )

    ser = StockItemCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    data = ser.validated_data
    sku = data.get("sku") or None
    item = create_stock_item(
        tenant=tenant,
        name=data["name"],
        unit=data.get("unit", "pcs"),
        sku=sku or None,
        qty_on_hand=data.get("qty_on_hand", 0),
        reorder_level=data.get("reorder_level", 0),
        cost_per_unit=data.get("cost_per_unit"),
        currency_code=data.get("currency_code"),
        branch=getattr(request, "branch", None),
    )
    return Response(
        envelope(data=StockItemSerializer(item).data, request_id=rid),
        status=status.HTTP_201_CREATED,
    )


@api_view(["GET", "PATCH", "DELETE"])
@permission_classes([tenant_permission(read=Cap.INVENTORY_READ, write=Cap.INVENTORY_WRITE)])
def stock_item_detail(request, item_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)

    try:
        item = selectors.get_stock_item(
            tenant, item_id, branch=getattr(request, "branch", None)
        )
    except StockItem.DoesNotExist:
        return Response(
            error_envelope(
                code="not_found", message="Stock item not found", request_id=rid
            ),
            status=status.HTTP_404_NOT_FOUND,
        )

    if request.method == "GET":
        return Response(
            envelope(data=StockItemSerializer(item).data, request_id=rid)
        )

    if not request.user or not request.user.is_authenticated:
        return Response(
            error_envelope(
                code="auth_required",
                message="Authentication required",
                request_id=rid,
            ),
            status=status.HTTP_401_UNAUTHORIZED,
        )

    if request.method == "DELETE":
        item = deactivate_stock_item(item)
        return Response(
            envelope(data=StockItemSerializer(item).data, request_id=rid)
        )

    ser = StockItemUpdateSerializer(data=request.data, partial=True)
    ser.is_valid(raise_exception=True)
    try:
        item = update_stock_item(item, **ser.validated_data)
    except ValueError as exc:
        return Response(
            error_envelope(
                code="validation_error", message=str(exc), request_id=rid
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(
        envelope(data=StockItemSerializer(item).data, request_id=rid)
    )


@api_view(["POST"])
@permission_classes([tenant_permission(read=Cap.INVENTORY_READ, write=Cap.INVENTORY_WRITE)])
def adjust_stock(request, item_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)

    if not request.user or not request.user.is_authenticated:
        return Response(
            error_envelope(
                code="auth_required",
                message="Authentication required",
                request_id=rid,
            ),
            status=status.HTTP_401_UNAUTHORIZED,
        )

    try:
        item = StockItem.objects.for_tenant(tenant).get(pk=item_id)
    except StockItem.DoesNotExist:
        return Response(
            error_envelope(code="not_found", message="Stock item not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )

    ser = StockAdjustSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    qty_before = str(item.qty_on_hand)
    try:
        movement = apply_stock_movement(
            tenant=tenant,
            stock_item=item,
            kind=ser.validated_data["kind"],
            qty_delta=ser.validated_data["qty_delta"],
            reason=ser.validated_data.get("reason", ""),
            request_id=rid or "",
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="stock_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )

    item.refresh_from_db()
    audit_request(
        request, action="stock.adjust", object_type="StockItem", object_id=item.id,
        payload={
            "name": item.name,
            "kind": ser.validated_data["kind"],
            "qty_delta": str(ser.validated_data["qty_delta"]),
            "reason": ser.validated_data.get("reason", ""),
            "movement_id": str(getattr(movement, "id", "") or ""),
        },
        before={"qty_on_hand": qty_before},
        after={"qty_on_hand": str(item.qty_on_hand)},
    )
    return Response(envelope(data=StockItemSerializer(item).data, request_id=rid))


def _serialize_low_stock_summary(summary: dict) -> dict:
    items = []
    for item in summary["items"]:
        items.append(
            {
                "id": str(item.id),
                "name": item.name,
                "sku": item.sku,
                "unit": item.unit,
                "qty_on_hand": str(item.qty_on_hand),
                "reorder_level": str(item.reorder_level),
                "branch_id": str(item.branch_id) if item.branch_id else None,
            }
        )
    return {
        "count": summary["count"],
        "items": items,
        "sample_names": list(summary["sample_names"]),
    }


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.INVENTORY_READ, write=Cap.INVENTORY_WRITE)])
def low_stock(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    qs = selectors.list_low_stock(tenant, branch=getattr(request, "branch", None))
    return Response(
        envelope(
            data=StockItemSerializer(qs, many=True).data,
            request_id=getattr(request, "request_id", None),
        )
    )


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.INVENTORY_READ, write=Cap.INVENTORY_WRITE)])
def low_stock_summary(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    summary = selectors.low_stock_summary(
        tenant, branch=getattr(request, "branch", None)
    )
    return Response(
        envelope(data=_serialize_low_stock_summary(summary), request_id=rid)
    )


@api_view(["POST"])
@permission_classes([tenant_permission(read=Cap.INVENTORY_READ, write=Cap.INVENTORY_WRITE)])
def low_stock_notify(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    if not request.user or not request.user.is_authenticated:
        return Response(
            error_envelope(
                code="auth_required",
                message="Authentication required",
                request_id=rid,
            ),
            status=status.HTTP_401_UNAUTHORIZED,
        )
    if request.user.role not in (User.Role.OWNER, User.Role.MANAGER):
        return Response(
            error_envelope(
                code="forbidden",
                message="Owner or manager required",
                request_id=rid,
            ),
            status=status.HTTP_403_FORBIDDEN,
        )
    data = notify_low_stock_stub(
        tenant=tenant, branch=getattr(request, "branch", None)
    )
    return Response(envelope(data=data, request_id=rid))


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.INVENTORY_READ, write=Cap.INVENTORY_WRITE)])
def movements(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    kind = (request.query_params.get("kind") or "").strip() or None
    if kind and kind not in StockMovement.Kind.values:
        return Response(
            error_envelope(
                code="validation_error",
                message=f"kind must be one of {list(StockMovement.Kind.values)}",
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    qs = selectors.list_movements(
        tenant,
        stock_item_id=request.query_params.get("stock_item") or None,
        kind=kind,
        limit=None,
    )
    rows, meta, perr = _page(qs, request, rid, cap=100)
    if perr:
        return perr
    return Response(
        envelope(data=StockMovementSerializer(rows, many=True).data, request_id=rid, meta=meta)
    )


@api_view(["GET", "POST"])
@permission_classes([tenant_permission(read=Cap.INVENTORY_READ, write=Cap.INVENTORY_WRITE)])
def waste_logs(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)

    if request.method == "GET":
        from datetime import date as date_cls

        category = (request.query_params.get("category") or "").strip() or None
        if category and category not in StockMovement.WasteCategory.values:
            return Response(
                error_envelope(
                    code="validation_error",
                    message=f"category must be one of {list(StockMovement.WasteCategory.values)}",
                    request_id=rid,
                ),
                status=status.HTTP_400_BAD_REQUEST,
            )

        def parse_day(key: str):
            raw = (request.query_params.get(key) or "").strip()
            if not raw:
                return None
            try:
                return date_cls.fromisoformat(raw)
            except ValueError:
                raise ValueError(f"{key} must be YYYY-MM-DD")

        try:
            from_date = parse_day("from")
            to_date = parse_day("to")
        except ValueError as exc:
            return Response(
                error_envelope(
                    code="validation_error", message=str(exc), request_id=rid
                ),
                status=status.HTTP_400_BAD_REQUEST,
            )

        qs = selectors.list_waste(
            tenant,
            from_date=from_date,
            to_date=to_date,
            category=category,
            stock_item_id=request.query_params.get("stock_item") or None,
            limit=None,
        )
        rows, meta, perr = _page(qs, request, rid, cap=100)
        if perr:
            return perr
        summary = selectors.waste_summary(rows)
        return Response(
            envelope(
                data=WasteLogSerializer(rows, many=True).data,
                request_id=rid,
                meta={**summary, **meta},
            )
        )

    if not request.user or not request.user.is_authenticated:
        return Response(
            error_envelope(
                code="auth_required",
                message="Authentication required",
                request_id=rid,
            ),
            status=status.HTTP_401_UNAUTHORIZED,
        )

    ser = WasteLogCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    data = ser.validated_data
    try:
        item = StockItem.objects.for_tenant(tenant).get(pk=data["stock_item_id"])
    except StockItem.DoesNotExist:
        return Response(
            error_envelope(
                code="not_found", message="Stock item not found", request_id=rid
            ),
            status=status.HTTP_404_NOT_FOUND,
        )
    try:
        movement = log_waste(
            tenant=tenant,
            stock_item=item,
            qty=data["qty"],
            category=data["category"],
            notes=data.get("notes", ""),
            request_id=rid or "",
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="stock_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    audit_request(
        request, action="stock.waste", object_type="StockItem", object_id=item.id,
        payload={
            "name": item.name,
            "qty": str(data["qty"]),
            "category": data["category"],
            "notes": data.get("notes", ""),
            "movement_id": str(movement.pk),
        },
    )
    movement = (
        StockMovement.objects.for_tenant(tenant)
        .select_related("stock_item")
        .get(pk=movement.pk)
    )
    return Response(
        envelope(data=WasteLogSerializer(movement).data, request_id=rid),
        status=status.HTTP_201_CREATED,
    )


@api_view(["GET", "POST"])
@permission_classes([tenant_permission(read=Cap.INVENTORY_READ, write=Cap.INVENTORY_WRITE)])
def stock_receives(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)

    if request.method == "GET":
        qs = selectors.list_receives(
            tenant, branch=getattr(request, "branch", None), limit=None
        )
        rows, meta, perr = _page(qs, request, rid, cap=50)
        if perr:
            return perr
        return Response(
            envelope(data=StockReceiveSerializer(rows, many=True).data, request_id=rid, meta=meta)
        )

    if not request.user or not request.user.is_authenticated:
        return Response(
            error_envelope(
                code="auth_required",
                message="Authentication required",
                request_id=rid,
            ),
            status=status.HTTP_401_UNAUTHORIZED,
        )

    ser = StockReceiveCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    data = ser.validated_data
    try:
        receive = create_stock_receive(
            tenant=tenant,
            branch=getattr(request, "branch", None),
            purchase_order_id=data.get("purchase_order_id"),
            supplier_id=data.get("supplier_id"),
            supplier_name=data.get("supplier_name", ""),
            reference=data.get("reference", ""),
            notes=data.get("notes", ""),
            received_at=data.get("received_at"),
            created_by=request.user if request.user.is_authenticated else None,
            request_id=rid or "",
            lines=list(data["lines"]),
        )
    except StockItem.DoesNotExist:
        return Response(
            error_envelope(
                code="not_found", message="Stock item not found", request_id=rid
            ),
            status=status.HTTP_404_NOT_FOUND,
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="stock_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )

    receive = selectors.get_receive(tenant, receive.id)
    return Response(
        envelope(data=StockReceiveSerializer(receive).data, request_id=rid),
        status=status.HTTP_201_CREATED,
    )


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.INVENTORY_READ, write=Cap.INVENTORY_WRITE)])
def stock_receive_detail(request, receive_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    try:
        receive = selectors.get_receive(tenant, receive_id)
    except StockReceive.DoesNotExist:
        return Response(
            error_envelope(code="not_found", message="Receive not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    return Response(
        envelope(data=StockReceiveSerializer(receive).data, request_id=rid)
    )


@api_view(["GET", "POST"])
@permission_classes([tenant_permission(read=Cap.INVENTORY_READ, write=Cap.INVENTORY_WRITE)])
def stock_transfers(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)

    if request.method == "GET":
        scope = (request.query_params.get("scope") or "").strip().lower()
        qs = selectors.list_transfers(
            tenant,
            branch=getattr(request, "branch", None),
            scope_all=scope == "all",
            limit=None,
        )
        rows, meta, perr = _page(qs, request, rid, cap=50)
        if perr:
            return perr
        return Response(
            envelope(data=StockTransferSerializer(rows, many=True).data, request_id=rid, meta=meta)
        )

    if not request.user or not request.user.is_authenticated:
        return Response(
            error_envelope(
                code="auth_required",
                message="Authentication required",
                request_id=rid,
            ),
            status=status.HTTP_401_UNAUTHORIZED,
        )

    ser = StockTransferCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    data = ser.validated_data
    from apps.core.models import Branch

    try:
        from_branch = Branch.objects.get(tenant=tenant, pk=data["from_branch_id"])
        to_branch = Branch.objects.get(tenant=tenant, pk=data["to_branch_id"])
    except Branch.DoesNotExist:
        return Response(
            error_envelope(code="not_found", message="Branch not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    try:
        transfer = create_stock_transfer(
            tenant=tenant,
            from_branch=from_branch,
            to_branch=to_branch,
            notes=data.get("notes", ""),
            transferred_at=data.get("transferred_at"),
            created_by=request.user if request.user.is_authenticated else None,
            request_id=rid or "",
            lines=list(data["lines"]),
        )
    except StockItem.DoesNotExist:
        return Response(
            error_envelope(
                code="not_found", message="Stock item not found", request_id=rid
            ),
            status=status.HTTP_404_NOT_FOUND,
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="stock_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )

    transfer = selectors.get_transfer(tenant, transfer.id)
    return Response(
        envelope(data=StockTransferSerializer(transfer).data, request_id=rid),
        status=status.HTTP_201_CREATED,
    )


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.INVENTORY_READ, write=Cap.INVENTORY_WRITE)])
def stock_transfer_detail(request, transfer_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    try:
        transfer = selectors.get_transfer(tenant, transfer_id)
    except StockTransfer.DoesNotExist:
        return Response(
            error_envelope(
                code="not_found", message="Transfer not found", request_id=rid
            ),
            status=status.HTTP_404_NOT_FOUND,
        )
    return Response(
        envelope(data=StockTransferSerializer(transfer).data, request_id=rid)
    )


@api_view(["GET", "POST"])
@permission_classes([tenant_permission(read=Cap.INVENTORY_READ, write=Cap.INVENTORY_WRITE)])
def recipe_components(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)

    if request.method == "GET":
        menu_item = request.query_params.get("menu_item")
        # Removed items keep their links for a restore, but are not listed (inventory.md).
        qs = selectors.list_recipe_components(
            tenant, menu_item_id=menu_item or None
        ).filter(menu_item__is_active=True)
        return Response(
            envelope(data=RecipeComponentSerializer(qs, many=True).data, request_id=rid)
        )

    if not request.user or not request.user.is_authenticated:
        return Response(
            error_envelope(
                code="auth_required",
                message="Authentication required",
                request_id=rid,
            ),
            status=status.HTTP_401_UNAUTHORIZED,
        )

    ser = RecipeComponentCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    data = ser.validated_data
    try:
        menu_item = MenuItem.objects.for_tenant(tenant).get(pk=data["menu_item_id"])
        stock_item = StockItem.objects.for_tenant(tenant).get(pk=data["stock_item_id"])
    except (MenuItem.DoesNotExist, StockItem.DoesNotExist):
        return Response(
            error_envelope(code="not_found", message="Menu or stock item not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )

    before = RecipeComponent.objects.for_tenant(tenant).filter(
        menu_item=menu_item, stock_item=stock_item
    ).first()
    comp = link_recipe_component(
        tenant=tenant,
        menu_item=menu_item,
        stock_item=stock_item,
        qty_per_sale=data["qty_per_sale"],
    )
    change = {"added": [], "removed": [], "updated": []}
    if before is None:
        change["added"].append(
            {"name": stock_item.name, "qty": str(comp.qty_per_sale), "unit": stock_item.unit}
        )
    elif before.qty_per_sale != comp.qty_per_sale:
        change["updated"].append({
            "name": stock_item.name,
            "before": str(before.qty_per_sale),
            "after": str(comp.qty_per_sale),
            "unit": stock_item.unit,
        })
    _audit_recipe_save(request, menu_item, {**change, "lines": recipe_lines(tenant, menu_item)})
    comp = selectors.list_recipe_components(tenant).get(pk=comp.pk)
    return Response(
        envelope(data=RecipeComponentSerializer(comp).data, request_id=rid),
        status=status.HTTP_201_CREATED,
    )


def _audit_recipe_save(request, menu_item: MenuItem, change: dict) -> None:
    """``inventory.recipe.save`` (audit.md); no row when nothing changed."""
    if not (change["added"] or change["removed"] or change["updated"]):
        return
    audit_request(
        request, action="inventory.recipe.save", object_type="MenuItem", object_id=menu_item.id,
        payload={"name": menu_item.name, **change},
    )


@api_view(["PUT", "DELETE"])
@permission_classes([tenant_permission(read=Cap.INVENTORY_READ, write=Cap.INVENTORY_WRITE)])
def recipe_detail(request, menu_item_id):
    """One dish's whole recipe — inventory.md § Recipe per dish."""
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    items = MenuItem.objects.for_tenant(tenant)
    if request.method == "PUT":
        items = items.filter(is_active=True)
    menu_item = items.filter(pk=menu_item_id).first()
    if menu_item is None:
        return Response(
            error_envelope(code="not_found", message="Menu item not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )

    if request.method == "DELETE":
        lines = delete_recipe(tenant=tenant, menu_item=menu_item)
        if not lines:
            return Response(
                error_envelope(
                    code="not_found", message="This dish has no recipe", request_id=rid
                ),
                status=status.HTTP_404_NOT_FOUND,
            )
        audit_request(
            request, action="inventory.recipe.delete", object_type="MenuItem",
            object_id=menu_item.id, payload={"name": menu_item.name, "lines": lines},
        )
        return Response(envelope(data={"deleted": len(lines)}, request_id=rid))

    ser = RecipeSaveSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    rows = ser.validated_data["components"]
    wanted = {row["stock_item_id"] for row in rows}
    stock = {s.pk: s for s in StockItem.objects.for_tenant(tenant).filter(pk__in=wanted)}
    if len(stock) != len(wanted):
        return Response(
            error_envelope(code="not_found", message="Stock item not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    try:
        change = save_recipe(
            tenant=tenant,
            menu_item=menu_item,
            components=[(stock[row["stock_item_id"]], row["qty_per_sale"]) for row in rows],
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="validation_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    _audit_recipe_save(request, menu_item, change)
    qs = selectors.list_recipe_components(tenant, menu_item_id=menu_item.id).order_by(
        "stock_item__name", "stock_item_id"
    )
    return Response(envelope(data=RecipeComponentSerializer(qs, many=True).data, request_id=rid))


@api_view(["GET", "POST"])
@permission_classes([tenant_permission(read=Cap.INVENTORY_READ, write=Cap.INVENTORY_WRITE)])
def suppliers(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)

    if request.method == "GET":
        active_raw = (request.query_params.get("active") or "1").strip().lower()
        if active_raw in ("", "all"):
            active_only = None
        elif active_raw in ("0", "false", "no"):
            active_only = False
        else:
            active_only = True
        qs = selectors.list_suppliers(tenant, active_only=active_only)
        return Response(
            envelope(data=SupplierSerializer(qs, many=True).data, request_id=rid)
        )

    if not request.user or not request.user.is_authenticated:
        return Response(
            error_envelope(
                code="auth_required",
                message="Authentication required",
                request_id=rid,
            ),
            status=status.HTTP_401_UNAUTHORIZED,
        )

    ser = SupplierCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    data = ser.validated_data
    try:
        supplier = create_supplier(
            tenant=tenant,
            name=data["name"],
            code=data.get("code", ""),
            phone=data.get("phone", ""),
            email=data.get("email", ""),
            gstin=data.get("gstin", ""),
            address=data.get("address", ""),
            contact_person=data.get("contact_person", ""),
            notes=data.get("notes", ""),
        )
    except ValueError as exc:
        return Response(
            error_envelope(
                code="validation_error", message=str(exc), request_id=rid
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(
        envelope(data=SupplierSerializer(supplier).data, request_id=rid),
        status=status.HTTP_201_CREATED,
    )


@api_view(["GET", "PATCH", "DELETE"])
@permission_classes([tenant_permission(read=Cap.INVENTORY_READ, write=Cap.INVENTORY_WRITE)])
def supplier_detail(request, supplier_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)

    try:
        supplier = selectors.get_supplier(tenant, supplier_id)
    except Supplier.DoesNotExist:
        return Response(
            error_envelope(
                code="not_found", message="Supplier not found", request_id=rid
            ),
            status=status.HTTP_404_NOT_FOUND,
        )

    if request.method == "GET":
        return Response(
            envelope(data=SupplierSerializer(supplier).data, request_id=rid)
        )

    if not request.user or not request.user.is_authenticated:
        return Response(
            error_envelope(
                code="auth_required",
                message="Authentication required",
                request_id=rid,
            ),
            status=status.HTTP_401_UNAUTHORIZED,
        )

    if request.method == "DELETE":
        supplier.is_active = False
        supplier.save(update_fields=["is_active", "updated_at"])
        return Response(
            envelope(data=SupplierSerializer(supplier).data, request_id=rid)
        )

    ser = SupplierUpdateSerializer(data=request.data, partial=True)
    ser.is_valid(raise_exception=True)
    try:
        supplier = update_supplier(supplier, **ser.validated_data)
    except ValueError as exc:
        return Response(
            error_envelope(
                code="validation_error", message=str(exc), request_id=rid
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(
        envelope(data=SupplierSerializer(supplier).data, request_id=rid)
    )


@api_view(["GET", "POST"])
@permission_classes([tenant_permission(read=Cap.INVENTORY_READ, write=Cap.INVENTORY_WRITE)])
def purchase_orders(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)

    if request.method == "GET":
        status_filter = (request.query_params.get("status") or "").strip() or None
        qs = selectors.list_purchase_orders(
            tenant,
            branch=getattr(request, "branch", None),
            status=status_filter,
            limit=None,
        )
        rows, meta, perr = _page(qs, request, rid, cap=50)
        if perr:
            return perr
        return Response(
            envelope(data=PurchaseOrderSerializer(rows, many=True).data, request_id=rid, meta=meta)
        )

    if not request.user or not request.user.is_authenticated:
        return Response(
            error_envelope(
                code="auth_required",
                message="Authentication required",
                request_id=rid,
            ),
            status=status.HTTP_401_UNAUTHORIZED,
        )

    ser = PurchaseOrderCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    data = ser.validated_data
    try:
        po = create_purchase_order(
            tenant=tenant,
            branch=getattr(request, "branch", None),
            supplier_id=data["supplier_id"],
            expected_at=data.get("expected_at"),
            notes=data.get("notes", ""),
            reference=data.get("reference", ""),
            created_by=request.user if request.user.is_authenticated else None,
            lines=list(data["lines"]),
        )
    except StockItem.DoesNotExist:
        return Response(
            error_envelope(
                code="not_found", message="Stock item not found", request_id=rid
            ),
            status=status.HTTP_404_NOT_FOUND,
        )
    except ValueError as exc:
        return Response(
            error_envelope(
                code="validation_error", message=str(exc), request_id=rid
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    po = selectors.get_purchase_order(tenant, po.id)
    return Response(
        envelope(data=PurchaseOrderSerializer(po).data, request_id=rid),
        status=status.HTTP_201_CREATED,
    )


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.INVENTORY_READ, write=Cap.INVENTORY_WRITE)])
def purchase_order_detail(request, po_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    try:
        po = selectors.get_purchase_order(tenant, po_id)
    except PurchaseOrder.DoesNotExist:
        return Response(
            error_envelope(
                code="not_found", message="Purchase order not found", request_id=rid
            ),
            status=status.HTTP_404_NOT_FOUND,
        )
    return Response(envelope(data=PurchaseOrderSerializer(po).data, request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(read=Cap.INVENTORY_READ, write=Cap.INVENTORY_WRITE)])
def purchase_order_mark_ordered(request, po_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    if not request.user or not request.user.is_authenticated:
        return Response(
            error_envelope(
                code="auth_required",
                message="Authentication required",
                request_id=rid,
            ),
            status=status.HTTP_401_UNAUTHORIZED,
        )
    try:
        po = selectors.get_purchase_order(tenant, po_id)
        po = mark_purchase_order_ordered(po)
    except PurchaseOrder.DoesNotExist:
        return Response(
            error_envelope(
                code="not_found", message="Purchase order not found", request_id=rid
            ),
            status=status.HTTP_404_NOT_FOUND,
        )
    except ValueError as exc:
        return Response(
            error_envelope(
                code="validation_error", message=str(exc), request_id=rid
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    po = selectors.get_purchase_order(tenant, po.id)
    return Response(envelope(data=PurchaseOrderSerializer(po).data, request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(read=Cap.INVENTORY_READ, write=Cap.INVENTORY_WRITE)])
def purchase_order_cancel(request, po_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    if not request.user or not request.user.is_authenticated:
        return Response(
            error_envelope(
                code="auth_required",
                message="Authentication required",
                request_id=rid,
            ),
            status=status.HTTP_401_UNAUTHORIZED,
        )
    try:
        po = selectors.get_purchase_order(tenant, po_id)
        po = cancel_purchase_order(po)
    except PurchaseOrder.DoesNotExist:
        return Response(
            error_envelope(
                code="not_found", message="Purchase order not found", request_id=rid
            ),
            status=status.HTTP_404_NOT_FOUND,
        )
    except ValueError as exc:
        return Response(
            error_envelope(
                code="validation_error", message=str(exc), request_id=rid
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    po = selectors.get_purchase_order(tenant, po.id)
    return Response(envelope(data=PurchaseOrderSerializer(po).data, request_id=rid))
