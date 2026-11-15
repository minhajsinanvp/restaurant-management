"""Superadmin → shop → **POS screen** (quick-bill.md § Short codes and top sellers, 2026-10-30):
the ★ Top sellers chip on the shop's POS, on or off; and (staff-shifts.md § Staff app
attendance, 2026-10-31) the attendance card + requests in the staff phone app. Platform superuser
only; the shop doesn't see them."""
from __future__ import annotations

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.core.exceptions import envelope, error_envelope
from apps.core.models import Tenant
from apps.core.permissions import IsPlatformSuperuser

SWITCHES = ("pos_top_sellers", "staff_app_attendance")
# business-day.md: the hour the shop's business day ends (0-8), also on Admin › Shop profile.
NUMBERS = ("day_end_hour",)


def pos_screen_settings(tenant: Tenant) -> dict:
    return {field: getattr(tenant, field) for field in SWITCHES + NUMBERS}


def _invalid(field: str, message: str, rid):
    return Response(
        error_envelope(
            code="validation_error", message=message, details={field: message}, request_id=rid
        ),
        status=status.HTTP_400_BAD_REQUEST,
    )


@api_view(["GET", "PATCH"])
@permission_classes([IsPlatformSuperuser])
def ops_tenant_pos_screen(request, tenant_id):
    """GET → ``{ pos_top_sellers, staff_app_attendance, day_end_hour }``. PATCH the switches as
    JSON booleans and ``day_end_hour`` as 0-8, else 400 naming the field (an
    empty body names ``pos_top_sellers``). Audited ``tenant.settings.update`` with before / after
    of what changed; nothing changed → no audit row."""
    from apps.audit.services import record_audit
    from apps.core.ops_views import _get_cafe_tenant

    rid = getattr(request, "request_id", None)
    tenant, err = _get_cafe_tenant(tenant_id, rid)
    if err:
        return err
    if request.method == "PATCH":
        body = request.data if isinstance(request.data, dict) else {}
        updates = {k: body[k] for k in SWITCHES + NUMBERS if k in body}
        if not updates:
            return _invalid(SWITCHES[0], f"Send one of: {', '.join(SWITCHES + NUMBERS)}", rid)
        for field, value in updates.items():
            if field in NUMBERS:
                from apps.core.views import _clean_day_end_hour

                clean, message = _clean_day_end_hour(value)
                if message:
                    return _invalid(field, message, rid)
                updates[field] = clean
            elif not isinstance(value, bool):
                return _invalid(field, f"{field} must be true or false", rid)
        changed = [k for k, v in updates.items() if getattr(tenant, k) != v]
        if changed:
            before = {k: getattr(tenant, k) for k in changed}
            for k in changed:
                setattr(tenant, k, updates[k])
            tenant.save(update_fields=changed)
            record_audit(
                action="tenant.settings.update",
                tenant=tenant,
                actor=request.user,
                object_type="tenant",
                object_id=str(tenant.id),
                request_id=rid or "",
                payload={
                    "before": before,
                    "after": {k: getattr(tenant, k) for k in changed},
                    "changed": changed,
                },
            )
    return Response(envelope(data=pos_screen_settings(tenant), request_id=rid))
