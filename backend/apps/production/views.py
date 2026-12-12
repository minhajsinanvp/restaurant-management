"""Production vs Sales HTTP API — production-vs-sales.md § API.

Every route is gated by ``inventory.production`` through ``apps.core.module_gates.ROUTE_MODULES``;
shop owner / shop admin only (``Cap.PRODUCTION_MANAGE``).
"""
from __future__ import annotations

from rest_framework import serializers, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.audit.services import audit_request
from apps.catalog.models import MenuItem
from apps.core.exceptions import envelope, error_envelope
from apps.core.permissions import tenant_permission
from apps.core.roles import Cap
from apps.production import selectors, services
from apps.production.models import EXTRA_COST_MAX, MAX_LINES, QTY_MAX, QTY_MIN, ProductionDish

CanManage = tenant_permission(read=Cap.PRODUCTION_MANAGE, write=Cap.PRODUCTION_MANAGE)


def _rid(request):
    return getattr(request, "request_id", None)


def _qty_field(required: bool):
    return serializers.DecimalField(
        max_digits=14,
        decimal_places=3,
        min_value=QTY_MIN,
        max_value=QTY_MAX,
        required=required,
        allow_null=not required,
    )


class _LineSerializer(serializers.Serializer):
    variant_id = serializers.UUIDField(required=False, allow_null=True)
    stock_item_id = serializers.UUIDField()
    qty_min = _qty_field(False)
    qty_normal = _qty_field(True)
    qty_max = _qty_field(False)


class _SaveSerializer(serializers.Serializer):
    make_mode = serializers.ChoiceField(choices=ProductionDish.MakeMode.choices, required=False)
    extra_cost_per_sale = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=0, max_value=EXTRA_COST_MAX, required=False
    )
    lines = _LineSerializer(many=True, max_length=MAX_LINES)


def _dish(request, menu_item_id):
    return MenuItem.objects.for_tenant(request.tenant).filter(pk=menu_item_id, is_active=True).first()


def _not_found(request) -> Response:
    return Response(
        error_envelope(code="not_found", message="Dish not found", request_id=_rid(request)),
        status=status.HTTP_404_NOT_FOUND,
    )


@api_view(["GET"])
@permission_classes([CanManage])
def recipes_view(request):
    return Response(envelope(data=selectors.recipe_list(request.tenant), request_id=_rid(request)))


@api_view(["GET", "PUT", "DELETE"])
@permission_classes([CanManage])
def recipe_detail_view(request, menu_item_id):
    tenant = request.tenant
    item = _dish(request, menu_item_id)
    if item is None:
        return _not_found(request)
    if request.method == "GET":
        return Response(envelope(data=selectors.recipe_detail(tenant, item), request_id=_rid(request)))

    if request.method == "DELETE":
        try:
            lines = services.delete_recipe(tenant=tenant, menu_item=item)
        except services.RecipeError as exc:
            return Response(
                error_envelope(code="not_found", message=str(exc), request_id=_rid(request)),
                status=status.HTTP_404_NOT_FOUND,
            )
        audit_request(
            request, action="production.recipe.delete", object_type="MenuItem",
            object_id=str(item.id), payload={"name": item.name, "lines": lines},
        )
        return Response(envelope(data=selectors.recipe_detail(tenant, item), request_id=_rid(request)))

    ser = _SaveSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    data = ser.validated_data
    try:
        change = services.save_recipe(
            tenant=tenant,
            menu_item=item,
            make_mode=data.get("make_mode"),
            extra_cost_per_sale=data.get("extra_cost_per_sale"),
            lines=[
                services.LineIn(
                    stock_item_id=ln["stock_item_id"],
                    variant_id=ln.get("variant_id"),
                    qty_normal=ln["qty_normal"],
                    qty_min=ln.get("qty_min"),
                    qty_max=ln.get("qty_max"),
                )
                for ln in data["lines"]
            ],
        )
    except services.RecipeError as exc:
        details = {exc.field: str(exc)} if exc.field else None
        return Response(
            error_envelope(
                code="validation_error", message=str(exc), details=details, request_id=_rid(request)
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    if change["changed"]:
        audit_request(
            request, action="production.recipe.save", object_type="MenuItem",
            object_id=str(item.id), payload={"name": item.name, **change},
        )
    return Response(envelope(data=selectors.recipe_detail(tenant, item), request_id=_rid(request)))
