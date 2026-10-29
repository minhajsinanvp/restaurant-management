"""Superadmin → shop → **Cook times** (service-speed.md § Superadmin cook times, 2026-10-29):
each item's Cooking time on / off and normal minutes, and the cook times sheet. Superadmin
only since the user asked for "cook time … in the superadmin only"; the shop's own sheet
endpoints and item saves refuse a change (``managed_by_support``)."""
from __future__ import annotations

from django.db import transaction
from django.http import HttpResponse
from rest_framework import serializers, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.audit.services import record_audit, snapshot
from apps.catalog.models import MenuItem
from apps.catalog.serializers import _cook_minutes_field
from apps.catalog.services import update_menu_item
from apps.core.exceptions import envelope, error_envelope
from apps.core.permissions import IsPlatformSuperuser

COOK_FIELDS = ("cooking_time", "cook_minutes")
MANAGED_MESSAGE = "Cooking times are set by MeelMate support."


def managed_by_support(rid) -> Response:
    """403 for the shop: cooking times are superadmin's (service-speed.md § 2)."""
    return Response(
        error_envelope(code="managed_by_support", message=MANAGED_MESSAGE, request_id=rid),
        status=status.HTTP_403_FORBIDDEN,
    )


class CookTimePatchSerializer(serializers.Serializer):
    cooking_time = serializers.BooleanField(required=False)
    cook_minutes = _cook_minutes_field()


def _active_items(tenant):
    return (
        MenuItem.objects.for_tenant(tenant)
        .filter(is_active=True)
        .select_related("category")
        .order_by("category__sort_order", "category__name", "sort_order", "name")
    )


def _row(item: MenuItem, normal) -> dict:
    return {
        "id": str(item.id),
        "name": item.name,
        "category_name": item.category.name if item.category_id else "",
        "cooking_time": bool(item.cooking_time),
        "cook_minutes": item.cook_minutes,
        "normal_minutes": normal.minutes,
        "normal_source": normal.source,
        "learned_minutes": normal.learned_minutes,
        "learned_lines": normal.learned_lines,
    }


def _shop(tenant_id, rid):
    from apps.core.ops_views import _get_cafe_tenant

    return _get_cafe_tenant(tenant_id, rid)


def sheet_response(tenant) -> HttpResponse:
    from apps.catalog.cook_times import XLSX_CONTENT_TYPE, build_sheet, sheet_filename

    response = HttpResponse(build_sheet(tenant), content_type=XLSX_CONTENT_TYPE)
    response["Content-Disposition"] = f'attachment; filename="{sheet_filename(tenant)}"'
    response["Cache-Control"] = "no-store"
    return response


def import_sheet(request, tenant, rid) -> Response:
    """Upload (multipart ``file``, .xlsx / .csv): all-or-nothing, 400 ``sheet_errors``
    ``[{row, message}]`` on any row error. Audited ``catalog.cook_times_import`` on the shop,
    actor = the superadmin."""
    from apps.catalog.cook_times import (
        AUDIT_MAX_ITEMS,
        SheetError,
        SheetErrors,
        import_rows,
        read_rows,
    )

    upload = request.FILES.get("file")
    if upload is None:
        message = "Pick the filled cook times sheet (.xlsx or .csv)."
        return Response(
            error_envelope(
                code="validation_error", message=message, details={"file": [message]},
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    try:
        rows = read_rows(upload)
        result = import_rows(tenant, rows)
    except SheetErrors as exc:
        return Response(
            error_envelope(
                code="sheet_errors", message=str(exc), details=exc.errors, request_id=rid
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    except SheetError as exc:
        return Response(
            error_envelope(
                code="validation_error", message=str(exc), details={"file": [str(exc)]},
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    record_audit(
        action="catalog.cook_times_import",
        tenant=tenant,
        actor=request.user,
        object_type="MenuItem",
        request_id=rid or "",
        payload={
            "file": (upload.name or "")[:120],
            "rows": len(rows),
            "updated": result.updated,
            "unchanged": result.unchanged,
            "items": result.changes[:AUDIT_MAX_ITEMS],
        },
    )
    return Response(
        envelope(data={"updated": result.updated, "unchanged": result.unchanged}, request_id=rid)
    )


@api_view(["GET", "POST"])
@permission_classes([IsPlatformSuperuser])
def ops_cook_times(request, tenant_id):
    """GET → ``{ kitchen_screen, items: [...] }`` (active items, menu order). POST = sheet upload."""
    from apps.orders.kitchen_times import normal_times_for_items

    rid = getattr(request, "request_id", None)
    tenant, err = _shop(tenant_id, rid)
    if err:
        return err
    if request.method == "POST":
        return import_sheet(request, tenant, rid)
    items = list(_active_items(tenant))
    normals = normal_times_for_items(tenant, items)
    data = {
        "kitchen_screen": tenant.has_feature("orders.kds"),
        "items": [_row(item, normals[item.id]) for item in items],
    }
    return Response(envelope(data=data, request_id=rid))


@api_view(["GET"])
@permission_classes([IsPlatformSuperuser])
def ops_cook_times_sheet(request, tenant_id):
    """The cook times sheet of this shop (.xlsx), as the shop download was."""
    rid = getattr(request, "request_id", None)
    tenant, err = _shop(tenant_id, rid)
    if err:
        return err
    return sheet_response(tenant)


@api_view(["PATCH"])
@permission_classes([IsPlatformSuperuser])
def ops_cook_time_item(request, tenant_id, item_id):
    """``{ cooking_time?, cook_minutes? }`` (1–180, null = learn) → the item's row. Audited
    ``catalog.item.update`` on the shop with what changed."""
    from apps.orders.kitchen_times import normal_times_for_items

    rid = getattr(request, "request_id", None)
    tenant, err = _shop(tenant_id, rid)
    if err:
        return err
    body = request.data if isinstance(request.data, dict) else {}
    if not any(k in body for k in COOK_FIELDS):
        message = "Send cooking_time and/or cook_minutes"
        return Response(
            error_envelope(
                code="validation_error", message=message,
                details={"cooking_time": [message]}, request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    ser = CookTimePatchSerializer(data=body, partial=True)
    ser.is_valid(raise_exception=True)
    item = _active_items(tenant).filter(pk=item_id).first()
    if item is None:
        return Response(
            error_envelope(code="not_found", message="Menu item not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    fields = {k: ser.validated_data[k] for k in COOK_FIELDS if k in ser.validated_data}
    before = snapshot(item, COOK_FIELDS)
    with transaction.atomic():
        update_menu_item(tenant=tenant, item=item, fields=fields)
    after = snapshot(item, COOK_FIELDS)
    changed = [k for k in COOK_FIELDS if before[k] != after[k]]
    if changed:
        record_audit(
            action="catalog.item.update",
            tenant=tenant,
            actor=request.user,
            object_type="MenuItem",
            object_id=str(item.id),
            request_id=rid or "",
            payload={
                "name": item.name,
                "changed": changed,
                "before": {k: before[k] for k in changed},
                "after": {k: after[k] for k in changed},
            },
        )
    normal = normal_times_for_items(tenant, [item])[item.id]
    return Response(envelope(data=_row(item, normal), request_id=rid))
