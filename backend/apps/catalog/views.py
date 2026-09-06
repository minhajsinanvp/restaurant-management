from __future__ import annotations

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from apps.catalog import selectors
from apps.catalog.models import Category
from apps.catalog.serializers import (
    CategoryCreateSerializer,
    CategorySerializer,
    MenuItemCreateSerializer,
    MenuItemSerializer,
)
from apps.catalog.services import create_category, create_menu_item
from apps.core.exceptions import envelope, error_envelope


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


@api_view(["GET", "POST"])
@permission_classes([AllowAny])
def categories(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)

    if request.method == "GET":
        qs = selectors.list_categories(tenant)
        return Response(
            envelope(data=CategorySerializer(qs, many=True).data, request_id=rid)
        )

    if not request.user or not request.user.is_authenticated:
        return Response(
            error_envelope(
                code="auth_required",
                message="Authentication required to create categories",
                request_id=rid,
            ),
            status=status.HTTP_401_UNAUTHORIZED,
        )

    ser = CategoryCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    cat = create_category(tenant=tenant, **ser.validated_data)
    return Response(
        envelope(data=CategorySerializer(cat).data, request_id=rid),
        status=status.HTTP_201_CREATED,
    )


@api_view(["GET", "POST"])
@permission_classes([AllowAny])
def menu_items(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)

    if request.method == "GET":
        category_id = request.query_params.get("category")
        qs = selectors.list_menu_items(tenant, category_id=category_id or None)
        return Response(
            envelope(data=MenuItemSerializer(qs, many=True).data, request_id=rid)
        )

    if not request.user or not request.user.is_authenticated:
        return Response(
            error_envelope(
                code="auth_required",
                message="Authentication required to create menu items",
                request_id=rid,
            ),
            status=status.HTTP_401_UNAUTHORIZED,
        )

    ser = MenuItemCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    data = ser.validated_data
    try:
        category = Category.objects.for_tenant(tenant).get(pk=data["category_id"])
    except Category.DoesNotExist:
        return Response(
            error_envelope(
                code="not_found",
                message="Category not found",
                request_id=rid,
            ),
            status=status.HTTP_404_NOT_FOUND,
        )

    item = create_menu_item(
        tenant=tenant,
        category=category,
        name=data["name"],
        base_price=data["base_price"],
        description=data.get("description", ""),
        currency_code=data.get("currency_code"),
        is_veg=data.get("is_veg"),
        sort_order=data.get("sort_order", 0),
    )
    item = selectors.get_menu_item(tenant, item.id)
    return Response(
        envelope(data=MenuItemSerializer(item).data, request_id=rid),
        status=status.HTTP_201_CREATED,
    )


@api_view(["GET"])
@permission_classes([AllowAny])
def menu_item_detail(request, item_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    item = selectors.get_menu_item(tenant, item_id)
    if item is None:
        return Response(
            error_envelope(
                code="not_found",
                message="Menu item not found",
                request_id=getattr(request, "request_id", None),
            ),
            status=status.HTTP_404_NOT_FOUND,
        )
    return Response(
        envelope(
            data=MenuItemSerializer(item).data,
            request_id=getattr(request, "request_id", None),
        )
    )
