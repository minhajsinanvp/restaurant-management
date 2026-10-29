"""Superadmin → shop → Printer → **Bill look** (receipt.md § Bill looks, 2026-10-29): how the
shop's bills look (Classic | Khamang style), the "Billing software: MeelMate" last line, the
Scan to pay QR on bills printed before payment and (2026-10-30) the waiter's name on bills.
Platform superuser only; the shop doesn't see it."""
from __future__ import annotations

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.core.exceptions import envelope, error_envelope
from apps.core.models import Tenant
from apps.core.permissions import IsPlatformSuperuser

SWITCHES = ("bill_brand_line", "bill_upi_qr", "bill_waiter_name")
FIELDS = ("bill_look", *SWITCHES)


def bill_look_settings(tenant: Tenant) -> dict:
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
def ops_tenant_bill_look(request, tenant_id):
    """GET → ``{ bill_look, bill_brand_line, bill_upi_qr, bill_waiter_name }``. PATCH any of
    them: ``bill_look`` one of ``Tenant.BillLook`` exactly, the switches JSON booleans, else 400
    naming the field (an empty body names ``bill_look``). Audited ``tenant.settings.update`` with before / after
    of what changed; nothing changed → no audit row."""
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
            return _invalid("bill_look", f"Send one of: {', '.join(FIELDS)}", rid)
        if "bill_look" in updates and updates["bill_look"] not in Tenant.BillLook.values:
            choices = ", ".join(Tenant.BillLook.values)
            return _invalid("bill_look", f"bill_look must be one of: {choices}", rid)
        for field in SWITCHES:
            if field in updates and not isinstance(updates[field], bool):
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
    return Response(envelope(data=bill_look_settings(tenant), request_id=rid))
