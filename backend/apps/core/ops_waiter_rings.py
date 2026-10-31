"""Superadmin → shop → **Waiter rings** (waiter-rings.md § 1, 2026-10-31): the three timed
reminders on the order taker's app, each on / off with its own minutes. Platform superuser
only; the shop doesn't see it."""
from __future__ import annotations

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.core.exceptions import envelope, error_envelope
from apps.core.models import Tenant
from apps.core.permissions import IsPlatformSuperuser

KINDS = ("food", "table", "parcel")
SWITCHES = tuple(f"ring_{kind}_on" for kind in KINDS)
MINUTES = tuple(f"ring_{kind}_minutes" for kind in KINDS)
FIELDS = tuple(f for kind in KINDS for f in (f"ring_{kind}_on", f"ring_{kind}_minutes"))
MINUTES_MIN, MINUTES_MAX = 1, 180


def waiter_rings_settings(tenant: Tenant) -> dict:
    return {field: getattr(tenant, field) for field in FIELDS}


def _invalid(field: str, message: str, rid):
    return Response(
        error_envelope(
            code="validation_error", message=message, details={field: message}, request_id=rid
        ),
        status=status.HTTP_400_BAD_REQUEST,
    )


@api_view(["GET", "PATCH"])
@permission_classes([IsPlatformSuperuser])
def ops_tenant_waiter_rings(request, tenant_id):
    """GET → the six ring fields. PATCH any subset: switches as JSON booleans, minutes as JSON
    integers 1–180, else 400 naming the field (an empty body names ``ring_food_on``). Audited
    ``tenant.settings.update`` with before / after of what changed; nothing changed → no row."""
    from apps.audit.services import record_audit
    from apps.core.ops_views import _get_cafe_tenant

    rid = getattr(request, "request_id", None)
    tenant, err = _get_cafe_tenant(tenant_id, rid)
    if err:
        return err
    if request.method == "PATCH":
        body = request.data if isinstance(request.data, dict) else {}
        updates = {k: body[k] for k in FIELDS if k in body}
        if not updates:
            return _invalid(FIELDS[0], f"Send one of: {', '.join(FIELDS)}", rid)
        for field, value in updates.items():
            if field in SWITCHES and not isinstance(value, bool):
                return _invalid(field, f"{field} must be true or false", rid)
            if field in MINUTES and (
                isinstance(value, bool)
                or not isinstance(value, int)
                or not MINUTES_MIN <= value <= MINUTES_MAX
            ):
                return _invalid(
                    field, f"{field} must be a whole number from {MINUTES_MIN} to {MINUTES_MAX}", rid
                )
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
    return Response(envelope(data=waiter_rings_settings(tenant), request_id=rid))
