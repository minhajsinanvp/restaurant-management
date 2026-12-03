from __future__ import annotations

from django.db import IntegrityError, transaction
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.audit.services import audit_request, snapshot
from apps.catalog import selectors
from apps.catalog.kitchen_note_services import (
    KitchenNoteError,
    create_kitchen_note,
    note_category_ids,
    update_kitchen_note,
)
from apps.catalog.models import Category, MenuItemVariant
from apps.catalog.ops_cook_times import managed_by_support
from apps.catalog.promotion_services import list_promoted, start_promotion, stop_promotion
from apps.catalog.modifier_services import (
    ModifierError,
    add_modifier_option,
    create_modifier_group,
    deactivate_modifier_group,
    deactivate_modifier_option,
    item_group_ids,
    set_item_modifier_groups,
    update_modifier_group,
    update_modifier_option,
)
from apps.catalog.serializers import (
    SHORT_CODE_TAKEN,
    CategoryCreateSerializer,
    CategoryImageUploadSerializer,
    CategorySerializer,
    CategoryUpdateSerializer,
    ItemAvailabilitySerializer,
    MenuItemCreateSerializer,
    MenuItemImageUploadSerializer,
    MenuItemSerializer,
    MenuItemUpdateSerializer,
    MenuItemVariantSerializer,
    ItemModifierGroupsSerializer,
    KitchenNoteCreateSerializer,
    KitchenNoteSerializer,
    KitchenNoteUpdateSerializer,
    ModifierGroupCreateSerializer,
    ModifierGroupSerializer,
    ModifierGroupUpdateSerializer,
    ModifierOptionInputSerializer,
    ModifierOptionSerializer,
    ModifierOptionUpdateSerializer,
    PromotionSerializer,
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
    set_item_sizes,
    set_items_availability,
    set_menu_item_image,
    update_category,
    update_menu_item,
    update_variant,
)
from apps.core.exceptions import envelope, error_envelope
from apps.core.permissions import tenant_permission
from apps.core.roles import Cap
from apps.core.staff_attribution import acting_staff


# Audited on update (price changes need before/after — docs/v2/types/audit.md).
_ITEM_AUDIT_FIELDS = (
    "name", "base_price", "packing_charge", "is_active", "is_available", "tax_profile_id",
    "category_id", "short_code", "cooking_time", "cook_minutes",
)
# Bulk availability audit keeps at most this many changed ids (item-availability.md § Bulk).
_AVAILABILITY_AUDIT_MAX_IDS = 200
_VARIANT_AUDIT_FIELDS = ("name", "short_name", "price", "is_active", "recipe_share")
# Modifier changes are audited like item price changes (modifiers.md, audit.md).
_MOD_GROUP_AUDIT_FIELDS = ("name", "min_select", "max_select", "is_active", "sort_order")
_MOD_OPTION_AUDIT_FIELDS = ("name", "price", "is_active", "sort_order")
# Preset kitchen notes (kitchen-notes.md, audit.md); category_ids joined with ",".
_KITCHEN_NOTE_AUDIT_FIELDS = ("text", "is_active", "sort_order")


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


def _short_code_taken(exc: IntegrityError, rid):
    """Two saves raced for one code: the DB constraint answers like the serializer check
    (quick-bill.md § Short codes). Any other integrity error is re-raised."""
    if "catalog_menuitem_tenant_short_code_uniq" not in str(exc):
        raise exc
    return Response(
        error_envelope(
            code="validation_error",
            message="Validation failed",
            details={"short_code": [SHORT_CODE_TAKEN]},
            request_id=rid,
        ),
        status=status.HTTP_400_BAD_REQUEST,
    )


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
        from apps.orders.kitchen_times import normal_times_for_items

        items = list(selectors.list_menu_items(tenant, category_id=category_id or None))
        # normal_minutes / normal_source for every item in one query (service-speed.md § 2).
        context = {
            "request": request,
            "normal_times": normal_times_for_items(tenant, items),
            "tenant": tenant,  # GST % per dish without a shop load per dish
        }
        return Response(
            envelope(
                data=MenuItemSerializer(items, many=True, context=context).data,
                request_id=rid,
            )
        )

    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    ser = MenuItemCreateSerializer(data=request.data, context={"tenant": tenant})
    ser.is_valid(raise_exception=True)
    data = ser.validated_data
    # service-speed.md § 2: cooking times are superadmin's since 2026-10-29. A new item starts
    # with cooking time on and learned minutes; asking for anything else is refused.
    if data.get("cooking_time", True) is not True or data.get("cook_minutes") is not None:
        return managed_by_support(rid)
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

    try:
        with transaction.atomic():
            item = create_menu_item(
                tenant=tenant,
                category=category,
                name=data["name"],
                base_price=data.get("base_price"),
                description=data.get("description", ""),
                currency_code=data.get("currency_code"),
                is_veg=data.get("is_veg"),
                tax_profile=tax_profile,
                sort_order=data.get("sort_order", 0),
                packing_charge=data.get("packing_charge"),
                short_code=data.get("short_code"),
                sizes=data.get("variants"),
            )
    except IntegrityError as exc:
        return _short_code_taken(exc, rid)
    except ValueError as exc:
        return Response(
            error_envelope(code="catalog_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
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

    ser = MenuItemUpdateSerializer(
        data=request.data, partial=True, context={"tenant": tenant, "item": item}
    )
    ser.is_valid(raise_exception=True)
    data = dict(ser.validated_data)
    # service-speed.md § 2: cooking times are superadmin's since 2026-10-29 (ops cook times).
    # A change refuses the whole save; the current value (an older Admin page) is dropped.
    for key in ("cooking_time", "cook_minutes"):
        if key in data:
            if data.pop(key) != getattr(item, key):
                return managed_by_support(rid)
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
        "name", "base_price", "description", "is_veg", "sort_order", "is_active", "is_available",
        "packing_charge", "short_code",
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
    sizes = data.get("variants")
    # Each size the save keeps or removes is audited like a Variants tab edit.
    sizes_before = (
        {
            v.id: snapshot(v, _VARIANT_AUDIT_FIELDS)
            for v in MenuItemVariant.objects.for_tenant(tenant).filter(item=item, is_active=True)
        }
        if sizes is not None
        else {}
    )
    try:
        with transaction.atomic():
            update_menu_item(tenant=tenant, item=item, fields=fields)
            if sizes is not None:
                set_item_sizes(tenant=tenant, item=item, sizes=sizes)
    except IntegrityError as exc:
        return _short_code_taken(exc, rid)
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
    for variant in MenuItemVariant.objects.for_tenant(tenant).filter(pk__in=sizes_before):
        audit_request(
            request, action="catalog.variant.update", object_type="MenuItemVariant",
            object_id=variant.id, payload={"item_id": str(item.id)}, before=sizes_before[variant.id],
            after=snapshot(variant, _VARIANT_AUDIT_FIELDS), only_if_changed=True,
        )
    item = selectors.get_menu_item(tenant, item_id)
    return Response(envelope(data=_item_data(item, request), request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.CATALOG_WRITE)])
def menu_items_availability(request):
    """Bulk available / not available — docs/v2/types/item-availability.md § Bulk."""
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    ser = ItemAvailabilitySerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    data = ser.validated_data
    is_available = data["is_available"]

    category = None
    item_ids = None
    if "category_id" in data:
        category = selectors.get_category(tenant, data["category_id"])
        if category is None:
            return Response(
                error_envelope(code="not_found", message="Category not found", request_id=rid),
                status=status.HTTP_404_NOT_FOUND,
            )
        scope = "category"
    elif "item_ids" in data:
        item_ids = list(dict.fromkeys(data["item_ids"]))
        scope = "items"
    else:
        scope = "all"

    with transaction.atomic():
        scope_ids, changed_ids = set_items_availability(
            tenant=tenant,
            is_available=is_available,
            item_ids=item_ids,
            category=category,
            all_items=scope == "all",
        )
        if item_ids is not None and len(scope_ids) != len(item_ids):
            # Unknown / other shop / removed id: fail the whole call (no partial update).
            transaction.set_rollback(True)
            found = {str(i) for i in scope_ids}
            missing = [str(i) for i in item_ids if str(i) not in found]
            return Response(
                error_envelope(
                    code="not_found",
                    message=f"{len(missing)} menu item(s) not found",
                    details={"item_ids": missing},
                    request_id=rid,
                ),
                status=status.HTTP_404_NOT_FOUND,
            )
        if changed_ids:
            payload = {
                "is_available": is_available,
                "scope": scope,
                "updated": len(changed_ids),
                "item_ids": [str(i) for i in changed_ids[:_AVAILABILITY_AUDIT_MAX_IDS]],
            }
            if category is not None:
                payload["category_id"] = str(category.id)
            audit_request(
                request,
                action="catalog.item.availability",
                object_type="MenuItem",
                object_id=str(changed_ids[0]) if len(changed_ids) == 1 else "",
                payload=payload,
            )

    return Response(
        envelope(
            data={
                "is_available": is_available,
                "item_ids": [str(i) for i in scope_ids],
                "changed_ids": [str(i) for i in changed_ids],
                "updated": len(changed_ids),
            },
            request_id=rid,
        )
    )


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.CATALOG_WRITE)])
def menu_items_cook_times_sheet(request):
    """Cook times sheet download: superadmin only since 2026-10-29 (service-speed.md
    § Superadmin cook times, ``ops/tenants/<id>/cook-times.xlsx``) → 403 for the shop."""
    _tenant, err = _require_tenant(request)
    if err:
        return err
    return managed_by_support(getattr(request, "request_id", None))


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.CATALOG_WRITE)])
def menu_items_cook_times_import(request):
    """Cook times sheet upload: superadmin only since 2026-10-29 (service-speed.md
    § Superadmin cook times, ``ops/tenants/<id>/cook-times/``) → 403 for the shop."""
    _tenant, err = _require_tenant(request)
    if err:
        return err
    return managed_by_support(getattr(request, "request_id", None))


TOP_ITEMS_DEFAULT_DAYS = 30
TOP_ITEMS_MAX_DAYS = 90
TOP_ITEMS_LIMIT = 24


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.MENU_READ, write=Cap.CATALOG_WRITE)])
def menu_items_top(request):
    """Most-sold active items of the last ``days`` (quick-bill.md § Short codes and top
    sellers): closed bills in the request branch (``X-Branch-Id``, else the whole shop).
    Empty while the shop's ``pos_top_sellers`` switch is off."""
    from apps.billing.selectors import top_sold_menu_items
    from apps.core.middleware import BRANCH_CODE_HEADER, BRANCH_ID_HEADER

    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)

    raw = (request.query_params.get("days") or "").strip()
    days = TOP_ITEMS_DEFAULT_DAYS
    if raw:
        try:
            days = int(raw)
        except ValueError:
            days = 0
        if not 1 <= days <= TOP_ITEMS_MAX_DAYS:
            message = f"days must be a whole number from 1 to {TOP_ITEMS_MAX_DAYS}"
            return Response(
                error_envelope(
                    code="validation_error",
                    message=message,
                    details={"days": [message]},
                    request_id=rid,
                ),
                status=status.HTTP_400_BAD_REQUEST,
            )
    # Superadmin hid the chip for this shop: no top sellers, so every screen opens on All.
    if not tenant.pos_top_sellers:
        return Response(envelope(data=[], request_id=rid))

    # The middleware always resolves a branch (default when no header); only an explicit
    # header narrows the list, else the whole shop counts.
    sent = request.META.get(BRANCH_ID_HEADER) or request.META.get(BRANCH_CODE_HEADER)
    branch = getattr(request, "branch", None) if sent else None
    rows = top_sold_menu_items(tenant, days=days, branch=branch, limit=TOP_ITEMS_LIMIT)
    return Response(
        envelope(
            data=[
                {"menu_item_id": str(row["menu_item_id"]), "quantity": str(row["quantity"])}
                for row in rows
            ],
            request_id=rid,
        )
    )


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.MENU_READ, write=Cap.CATALOG_WRITE)])
def menu_items_promoted(request):
    """Promotions on now (promote-item.md § Read): the web POS polls this every minute."""
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    rows = list_promoted(tenant)
    return Response(
        envelope(
            data=[
                {"menu_item_id": str(row.menu_item_id), "promotion": PromotionSerializer(row).data}
                for row in rows
            ],
            request_id=rid,
        )
    )


@api_view(["POST"])
@permission_classes([tenant_permission(write=Cap.CATALOG_WRITE)])
def menu_item_promote(request, item_id):
    """Promote on / off (promote-item.md § Write). Idempotent; audited only when it changes."""
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err
    body = request.data if isinstance(request.data, dict) else {}
    promoted = body.get("promoted")
    if not isinstance(promoted, bool):
        message = "promoted must be true or false"
        return Response(
            error_envelope(
                code="validation_error",
                message=message,
                details={"promoted": [message]},
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    item = selectors.get_menu_item(tenant, item_id)
    if item is None or not item.is_active:
        return Response(
            error_envelope(code="not_found", message="Menu item not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )

    user = acting_staff(request)
    with transaction.atomic():
        if promoted:
            promotion, created = start_promotion(tenant=tenant, item=item, user=user)
            if created:
                audit_request(
                    request,
                    action="catalog.item.promote",
                    object_type="MenuItem",
                    object_id=item.id,
                    payload={
                        "menu_item_id": str(item.id),
                        "name": item.name,
                        "ends_at": promotion.ends_at.isoformat(),
                    },
                )
        else:
            stopped = stop_promotion(tenant=tenant, item=item, user=user)
            promotion = None
            if stopped is not None:
                audit_request(
                    request,
                    action="catalog.item.promote_stop",
                    object_type="MenuItem",
                    object_id=item.id,
                    payload={
                        "menu_item_id": str(item.id),
                        "name": item.name,
                        "started_at": stopped.started_at.isoformat(),
                    },
                )
    return Response(
        envelope(
            data={
                "menu_item_id": str(item.id),
                "promotion": PromotionSerializer(promotion).data if promotion else None,
            },
            request_id=rid,
        )
    )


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
            recipe_share=data.get("recipe_share"),
            short_name=data.get("short_name"),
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


# --- modifiers (docs/v2/types/modifiers.md) ---------------------------------------------


def _modifier_error(exc, rid):
    return Response(
        error_envelope(code="validation_error", message=str(exc), request_id=rid),
        status=status.HTTP_400_BAD_REQUEST,
    )


def _flag(request, name: str) -> bool:
    return (request.query_params.get(name) or "").strip().lower() in ("1", "true", "yes")


def _group_data(request, tenant, group_id):
    """Group payload; options active only unless ``?include_inactive=1`` (modifiers.md)."""
    group = selectors.get_modifier_group(
        tenant, group_id, include_inactive_options=_flag(request, "include_inactive")
    )
    return ModifierGroupSerializer(group).data


@api_view(["GET", "POST"])
@permission_classes([tenant_permission(read=Cap.MENU_READ, write=Cap.CATALOG_WRITE)])
def modifier_groups(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)

    if request.method == "GET":
        qs = selectors.list_modifier_groups(
            tenant, include_inactive=_flag(request, "include_inactive")
        )
        return Response(
            envelope(data=ModifierGroupSerializer(qs, many=True).data, request_id=rid)
        )

    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err
    ser = ModifierGroupCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    data = ser.validated_data
    try:
        group = create_modifier_group(
            tenant=tenant,
            name=data["name"],
            min_select=data.get("min_select", 0),
            max_select=data.get("max_select", 1),
            sort_order=data.get("sort_order", 0),
            options=data.get("options") or [],
        )
    except ModifierError as exc:
        return _modifier_error(exc, rid)
    payload = _group_data(request, tenant, group.id)
    audit_request(
        request,
        action="catalog.modifier.group.create",
        object_type="ModifierGroup",
        object_id=group.id,
        payload={
            "name": group.name,
            "min_select": group.min_select,
            "max_select": group.max_select,
            "reactivated": bool(getattr(group, "reactivated", False)),
            "options": [{"name": o["name"], "price": o["price"]} for o in payload["options"]],
        },
    )
    return Response(envelope(data=payload, request_id=rid), status=status.HTTP_201_CREATED)


@api_view(["PATCH", "DELETE"])
@permission_classes([tenant_permission(read=Cap.MENU_READ, write=Cap.CATALOG_WRITE)])
def modifier_group_detail(request, group_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    group = selectors.get_modifier_group(tenant, group_id)
    if group is None:
        return Response(
            error_envelope(code="not_found", message="Modifier group not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    before = snapshot(group, _MOD_GROUP_AUDIT_FIELDS)
    if request.method == "DELETE":
        fields = {"is_active": False}
    else:
        ser = ModifierGroupUpdateSerializer(data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        fields = dict(ser.validated_data)
        if not fields:
            return Response(
                error_envelope(
                    code="validation_error", message="No fields to update", request_id=rid
                ),
                status=status.HTTP_400_BAD_REQUEST,
            )
    try:
        group = update_modifier_group(tenant=tenant, group=group, fields=fields)
    except ModifierError as exc:
        return _modifier_error(exc, rid)
    audit_request(
        request,
        action="catalog.modifier.group.update",
        object_type="ModifierGroup",
        object_id=group.id,
        payload={"name": group.name},
        before=before,
        after=snapshot(group, _MOD_GROUP_AUDIT_FIELDS),
        only_if_changed=True,
    )
    return Response(envelope(data=_group_data(request, tenant, group.id), request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(read=Cap.MENU_READ, write=Cap.CATALOG_WRITE)])
def modifier_group_options(request, group_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    group = selectors.get_modifier_group(tenant, group_id)
    if group is None:
        return Response(
            error_envelope(code="not_found", message="Modifier group not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    ser = ModifierOptionInputSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    data = ser.validated_data
    try:
        option = add_modifier_option(
            tenant=tenant,
            group=group,
            name=data["name"],
            price=data.get("price"),
            sort_order=data.get("sort_order"),
        )
    except ModifierError as exc:
        return _modifier_error(exc, rid)
    audit_request(
        request,
        action="catalog.modifier.option.create",
        object_type="ModifierOption",
        object_id=option.id,
        payload={
            "group_id": str(group.id),
            "group_name": group.name,
            "name": option.name,
            "price": f"{option.price:.2f}",
            "reactivated": bool(getattr(option, "reactivated", False)),
        },
    )
    return Response(
        envelope(data=ModifierOptionSerializer(option).data, request_id=rid),
        status=status.HTTP_201_CREATED,
    )


@api_view(["PATCH", "DELETE"])
@permission_classes([tenant_permission(read=Cap.MENU_READ, write=Cap.CATALOG_WRITE)])
def modifier_option_detail(request, option_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    option = selectors.get_modifier_option(tenant, option_id)
    if option is None:
        return Response(
            error_envelope(code="not_found", message="Modifier option not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    before = snapshot(option, _MOD_OPTION_AUDIT_FIELDS)
    if request.method == "DELETE":
        fields = {"is_active": False}
    else:
        ser = ModifierOptionUpdateSerializer(data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        fields = dict(ser.validated_data)
        if not fields:
            return Response(
                error_envelope(
                    code="validation_error", message="No fields to update", request_id=rid
                ),
                status=status.HTTP_400_BAD_REQUEST,
            )
    try:
        option = update_modifier_option(tenant=tenant, option=option, fields=fields)
    except ModifierError as exc:
        return _modifier_error(exc, rid)
    audit_request(
        request,
        action="catalog.modifier.option.update",
        object_type="ModifierOption",
        object_id=option.id,
        payload={"group_id": str(option.group_id), "name": option.name},
        before=before,
        after=snapshot(option, _MOD_OPTION_AUDIT_FIELDS),
        only_if_changed=True,
    )
    return Response(envelope(data=ModifierOptionSerializer(option).data, request_id=rid))


@api_view(["PUT"])
@permission_classes([tenant_permission(read=Cap.MENU_READ, write=Cap.CATALOG_WRITE)])
def item_modifier_groups(request, item_id):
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
            error_envelope(code="not_found", message="Menu item not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    ser = ItemModifierGroupsSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    before = item_group_ids(tenant, item)
    try:
        after = set_item_modifier_groups(
            tenant=tenant, item=item, group_ids=ser.validated_data["group_ids"]
        )
    except ModifierError as exc:
        return _modifier_error(exc, rid)
    if before != after:
        audit_request(
            request,
            action="catalog.modifier.item_groups",
            object_type="MenuItem",
            object_id=item.id,
            payload={"name": item.name},
            before={"group_ids": ",".join(before)},
            after={"group_ids": ",".join(after)},
        )
    item = selectors.get_menu_item(tenant, item_id)
    return Response(envelope(data=_item_data(item, request), request_id=rid))


# --- preset kitchen notes (docs/v2/types/kitchen-notes.md) ------------------------------


def _note_audit_snapshot(note) -> dict[str, str]:
    return {
        **snapshot(note, _KITCHEN_NOTE_AUDIT_FIELDS),
        "category_ids": ",".join(note_category_ids(note)),
    }


def _note_data(tenant, note_id):
    return KitchenNoteSerializer(selectors.get_kitchen_note(tenant, note_id)).data


@api_view(["GET", "POST"])
@permission_classes([tenant_permission(read=Cap.MENU_READ, write=Cap.CATALOG_WRITE)])
def kitchen_notes(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)

    if request.method == "GET":
        qs = selectors.list_kitchen_notes(
            tenant, include_inactive=_flag(request, "include_inactive")
        )
        return Response(envelope(data=KitchenNoteSerializer(qs, many=True).data, request_id=rid))

    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err
    ser = KitchenNoteCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    data = ser.validated_data
    try:
        note = create_kitchen_note(
            tenant=tenant,
            text=data["text"],
            category_ids=data.get("category_ids") or [],
            sort_order=data.get("sort_order"),
        )
    except KitchenNoteError as exc:
        return _modifier_error(exc, rid)
    payload = _note_data(tenant, note.id)
    audit_request(
        request,
        action="catalog.kitchen_note.create",
        object_type="KitchenNote",
        object_id=note.id,
        payload={
            "text": note.text,
            "category_ids": payload["category_ids"],
            "sort_order": note.sort_order,
            "reactivated": bool(getattr(note, "reactivated", False)),
        },
    )
    return Response(envelope(data=payload, request_id=rid), status=status.HTTP_201_CREATED)


@api_view(["PATCH", "DELETE"])
@permission_classes([tenant_permission(read=Cap.MENU_READ, write=Cap.CATALOG_WRITE)])
def kitchen_note_detail(request, note_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    note = selectors.get_kitchen_note(tenant, note_id)
    if note is None:
        return Response(
            error_envelope(code="not_found", message="Kitchen note not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    before = _note_audit_snapshot(note)
    if request.method == "DELETE":
        fields = {"is_active": False}
    else:
        ser = KitchenNoteUpdateSerializer(data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        fields = dict(ser.validated_data)
        if not fields:
            return Response(
                error_envelope(
                    code="validation_error", message="No fields to update", request_id=rid
                ),
                status=status.HTTP_400_BAD_REQUEST,
            )
    try:
        note = update_kitchen_note(tenant=tenant, note=note, fields=fields)
    except KitchenNoteError as exc:
        return _modifier_error(exc, rid)
    audit_request(
        request,
        action="catalog.kitchen_note.update",
        object_type="KitchenNote",
        object_id=note.id,
        payload={"text": note.text},
        before=before,
        after=_note_audit_snapshot(note),
        only_if_changed=True,
    )
    return Response(envelope(data=_note_data(tenant, note.id), request_id=rid))
