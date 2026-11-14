"""Superadmin → shop: the expense voucher printing switch (expenses.md § Voucher slip).
Platform superuser only; the shop can't change it."""
from __future__ import annotations

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.core.exceptions import envelope, error_envelope
from apps.core.permissions import IsPlatformSuperuser

FIELD = "expense_voucher_print"


@api_view(["GET", "PATCH"])
@permission_classes([IsPlatformSuperuser])
def ops_tenant_expenses(request, tenant_id):
    """GET / PATCH ``{ expense_voucher_print }``. Audited ``tenant.settings.update`` (before /
    after) when it changes."""
    from apps.audit.services import record_audit
    from apps.core.ops_views import _get_cafe_tenant
    from apps.expenses.services import get_settings

    rid = getattr(request, "request_id", None)
    tenant, err = _get_cafe_tenant(tenant_id, rid)
    if err:
        return err
    row = get_settings(tenant)
    if request.method == "PATCH":
        body = request.data if isinstance(request.data, dict) else {}
        value = body.get(FIELD)
        if not isinstance(value, bool):
            message = f"{FIELD} must be true or false"
            return Response(
                error_envelope(code="validation_error", message=message, details={FIELD: message},
                               request_id=rid),
                status=status.HTTP_400_BAD_REQUEST,
            )
        if row.voucher_print != value:
            before = row.voucher_print
            row.voucher_print = value
            row.save(update_fields=["voucher_print", "updated_at"])
            record_audit(
                action="tenant.settings.update",
                tenant=tenant,
                actor=request.user,
                object_type="tenant",
                object_id=str(tenant.id),
                request_id=rid or "",
                payload={"before": {FIELD: before}, "after": {FIELD: value}, "changed": [FIELD]},
            )
    return Response(envelope(data={FIELD: row.voucher_print}, request_id=rid))
