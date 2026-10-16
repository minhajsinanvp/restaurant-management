from __future__ import annotations

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.audit.services import audit_request, snapshot
from apps.catalog import selectors
from apps.catalog.models import Category
from apps.catalog.serializers import (
    CategoryCreateSerializer,
    CategoryImageUploadSerializer,
    CategorySerializer,
    CategoryUpdateSerializer,
    MenuItemCreateSerializer,
    MenuItemImageUploadSerializer,
    MenuItemSerializer,
    MenuItemUpdateSerializer,
    MenuItemVariantSerializer,
    VariantCreateSerializer,
    VariantUpdateSerializer,
)
from apps.catalog.services import (
    add_variant,
    clear_category_image,
    clear_menu_item_image,
    create_category,
    create_menu_item,
    deactivate_category,
    deactivate_menu_item,
    deactivate_variant,
    set_category_image,
    set_menu_item_image,
    update_category,
    update_menu_item,
    update_variant,
)
from apps.core.exceptions import envelope, error_envelope
from apps.core.permissions import tenant_permission
from apps.core.roles import Cap


# Audited on update (price changes need before/after — docs/v2/types/audit.md).
_ITEM_AUDIT_FIELDS = ("name", "base_price", "is_active", "tax_profile_id", "category_id")
_VARIANT_AUDIT_FIELDS = ("name", "price", "is_active")


def _category_data(cat, request):
    return CategorySerializer(cat, context={"request": request}).data


def _item_data(item, request):
    return MenuItemSerializer(item, context={"request": request}).data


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


def _require_auth(request, rid):
    if not request.user or not request.user.is_authenticated:
        return Response(
            error_envelope(
                code="auth_required",
                message="Authentication required",
                request_id=rid,
            ),
            status=status.HTTP_401_UNAUTHORIZED,
        )
    return None


@api_view(["GET", "POST"])
@permission_classes([tenant_permission(read=Cap.MENU_READ, write=Cap.CATALOG_WRITE)])
def categories(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)

    if request.method == "GET":
        qs = selectors.list_categories(tenant)
        return Response(
            envelope(
                data=CategorySerializer(
                    qs, many=True, context={"request": request}
                ).data,
                request_id=rid,
            )
        )

    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    ser = CategoryCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    cat = create_category(tenant=tenant, **ser.validated_data)
    return Response(
        envelope(data=_category_data(cat, request), request_id=rid),
        status=status.HTTP_201_CREATED,
    )


@api_view(["PATCH", "DELETE"])
@permission_classes([tenant_permission(read=Cap.MENU_READ, write=Cap.CATALOG_WRITE)])
def category_detail(request, category_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    cat = selectors.get_category(tenant, category_id)
    if cat is None:
        return Response(
            error_envelope(code="not_found", message="Category not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )

    if request.method == "DELETE":
        cat = deactivate_category(tenant=tenant, category=cat)
        return Response(envelope(data=_category_data(cat, request), request_id=rid))

    ser = CategoryUpdateSerializer(data=request.data, partial=True)
    ser.is_valid(raise_exception=True)
    if not ser.validated_data:
        return Response(
            error_envelope(code="validation_error", message="No fields to update", request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    try:
        cat = update_category(tenant=tenant, category=cat, **ser.validated_data)
    except ValueError as exc:
        return Response(
            error_envelope(code="catalog_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(envelope(data=_category_data(cat, request), request_id=rid))


def _reject_image(request, rid):
    """400 unless ``image`` is a real JPEG/PNG/WebP within the size limit (catalog.md)."""
    from apps.catalog.uploads import ImageRejected, validate_catalog_image

    try:
        validate_catalog_image(request.FILES.get("image"))
    except ImageRejected as exc:
        return Response(
            error_envelope(
                code="validation_error",
                message=str(exc),
                details={"image": [str(exc)]},
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return None


@api_view(["POST", "DELETE"])
@permission_classes([tenant_permission(read=Cap.MENU_READ, write=Cap.CATALOG_WRITE)])
def category_image(request, category_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    cat = selectors.get_category(tenant, category_id)
    if cat is None:
        return Response(
            error_envelope(code="not_found", message="Category not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )

    if request.method == "DELETE":
        try:
            cat = clear_category_image(tenant=tenant, category=cat)
        except ValueError as exc:
            return Response(
                error_envelope(code="catalog_error", message=str(exc), request_id=rid),
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(envelope(data=_category_data(cat, request), request_id=rid))

    bad = _reject_image(request, rid)
    if bad:
        return bad
    ser = CategoryImageUploadSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        cat = set_category_image(
            tenant=tenant, category=cat, image=ser.validated_data["image"]
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="catalog_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(envelope(data=_category_data(cat, request), request_id=rid))


@api_view(["GET", "POST"])
@permission_classes([tenant_permission(read=Cap.MENU_READ, write=Cap.CATALOG_WRITE)])
def menu_items(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)

    if request.method == "GET":
        category_id = request.query_params.get("category")
        qs = selectors.list_menu_items(tenant, category_id=category_id or None)
        return Response(
            envelope(
                data=MenuItemSerializer(
                    qs, many=True, context={"request": request}
                ).data,
                request_id=rid,
            )
        )

    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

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

    tax_profile = None
    if data.get("tax_profile_id"):
        from apps.core.models import TaxProfile

        try:
            tax_profile = TaxProfile.objects.for_tenant(tenant).get(
                pk=data["tax_profile_id"]
            )
        except TaxProfile.DoesNotExist:
            return Response(
                error_envelope(
                    code="not_found", message="Tax profile not found", request_id=rid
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
        tax_profile=tax_profile,
        sort_order=data.get("sort_order", 0),
    )
    item = selectors.get_menu_item(tenant, item.id)
    return Response(
        envelope(data=_item_data(item, request), request_id=rid),
        status=status.HTTP_201_CREATED,
    )


@api_view(["GET", "PATCH", "DELETE"])
@permission_classes([tenant_permission(read=Cap.MENU_READ, write=Cap.CATALOG_WRITE)])
def menu_item_detail(request, item_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    item = selectors.get_menu_item(tenant, item_id)
    if item is None:
        return Response(
            error_envelope(
                code="not_found",
                message="Menu item not found",
                request_id=rid,
            ),
            status=status.HTTP_404_NOT_FOUND,
        )

    if request.method == "GET":
        return Response(envelope(data=_item_data(item, request), request_id=rid))

    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    if request.method == "DELETE":
        item = deactivate_menu_item(tenant=tenant, item=item)
        item = selectors.get_menu_item(tenant, item.id)
        return Response(envelope(data=_item_data(item, request), request_id=rid))

    ser = MenuItemUpdateSerializer(data=request.data, partial=True)
    ser.is_valid(raise_exception=True)
    data = ser.validated_data
    if not data:
        return Response(
            error_envelope(code="validation_error", message="No fields to update", request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )

    fields: dict = {}
    if "category_id" in data:
        try:
            fields["category"] = Category.objects.for_tenant(tenant).get(
                pk=data["category_id"]
            )
        except Category.DoesNotExist:
            return Response(
                error_envelope(
                    code="not_found", message="Category not found", request_id=rid
                ),
                status=status.HTTP_404_NOT_FOUND,
            )
    for key in (
        "name", "base_price", "description", "is_veg", "sort_order", "is_active", "print_station",
    ):
        if key in data:
            fields[key] = data[key]
    if "tax_profile_id" in data:
        tid = data["tax_profile_id"]
        if tid is None:
            fields["tax_profile"] = None
        else:
            from apps.core.models import TaxProfile

            try:
                fields["tax_profile"] = TaxProfile.objects.for_tenant(tenant).get(pk=tid)
            except TaxProfile.DoesNotExist:
                return Response(
                    error_envelope(
                        code="not_found", message="Tax profile not found", request_id=rid
                    ),
                    status=status.HTTP_404_NOT_FOUND,
                )

    before = snapshot(item, _ITEM_AUDIT_FIELDS)
    try:
        update_menu_item(tenant=tenant, item=item, fields=fields)
    except ValueError as exc:
        return Response(
            error_envelope(code="catalog_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    audit_request(
        request, action="catalog.item.update", object_type="MenuItem", object_id=item.id,
        payload={"name": item.name}, before=before,
        after=snapshot(item, _ITEM_AUDIT_FIELDS), only_if_changed=True,
    )
    item = selectors.get_menu_item(tenant, item_id)
    return Response(envelope(data=_item_data(item, request), request_id=rid))


@api_view(["POST", "DELETE"])
@permission_classes([tenant_permission(read=Cap.MENU_READ, write=Cap.CATALOG_WRITE)])
def menu_item_image(request, item_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    item = selectors.get_menu_item(tenant, item_id)
    if item is None:
        return Response(
            error_envelope(
                code="not_found", message="Menu item not found", request_id=rid
            ),
            status=status.HTTP_404_NOT_FOUND,
        )

    if request.method == "DELETE":
        try:
            item = clear_menu_item_image(tenant=tenant, item=item)
        except ValueError as exc:
            return Response(
                error_envelope(code="catalog_error", message=str(exc), request_id=rid),
                status=status.HTTP_400_BAD_REQUEST,
            )
        item = selectors.get_menu_item(tenant, item.id)
        return Response(envelope(data=_item_data(item, request), request_id=rid))

    bad = _reject_image(request, rid)
    if bad:
        return bad
    ser = MenuItemImageUploadSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        item = set_menu_item_image(
            tenant=tenant, item=item, image=ser.validated_data["image"]
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="catalog_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    item = selectors.get_menu_item(tenant, item.id)
    return Response(envelope(data=_item_data(item, request), request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(read=Cap.MENU_READ, write=Cap.CATALOG_WRITE)])
def item_variants(request, item_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    item = selectors.get_menu_item(tenant, item_id)
    if item is None or not item.is_active:
        return Response(
            error_envelope(code="not_found", message="Menu item not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )

    ser = VariantCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    data = ser.validated_data
    try:
        variant = add_variant(
            tenant=tenant,
            item=item,
            name=data["name"],
            price=data["price"],
            sort_order=data.get("sort_order", 0),
            currency_code=data.get("currency_code"),
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="catalog_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(
        envelope(data=MenuItemVariantSerializer(variant).data, request_id=rid),
        status=status.HTTP_201_CREATED,
    )


@api_view(["PATCH", "DELETE"])
@permission_classes([tenant_permission(read=Cap.MENU_READ, write=Cap.CATALOG_WRITE)])
def variant_detail(request, variant_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    variant = selectors.get_variant(tenant, variant_id)
    if variant is None:
        return Response(
            error_envelope(code="not_found", message="Variant not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )

    if request.method == "DELETE":
        variant = deactivate_variant(tenant=tenant, variant=variant)
        return Response(
            envelope(data=MenuItemVariantSerializer(variant).data, request_id=rid)
        )

    ser = VariantUpdateSerializer(data=request.data, partial=True)
    ser.is_valid(raise_exception=True)
    if not ser.validated_data:
        return Response(
            error_envelope(code="validation_error", message="No fields to update", request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    before = snapshot(variant, _VARIANT_AUDIT_FIELDS)
    try:
        variant = update_variant(
            tenant=tenant, variant=variant, fields=dict(ser.validated_data)
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="catalog_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    audit_request(
        request, action="catalog.variant.update", object_type="MenuItemVariant",
        object_id=variant.id, payload={"item_id": str(variant.item_id)}, before=before,
        after=snapshot(variant, _VARIANT_AUDIT_FIELDS), only_if_changed=True,
    )
    return Response(
        envelope(data=MenuItemVariantSerializer(variant).data, request_id=rid)
    )
