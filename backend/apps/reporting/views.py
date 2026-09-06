from __future__ import annotations

from datetime import date

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from apps.core.exceptions import envelope, error_envelope
from apps.reporting.services import build_day_report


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


@api_view(["GET"])
@permission_classes([AllowAny])
def day_report(request):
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

    day = None
    raw = request.query_params.get("date")
    if raw:
        try:
            day = date.fromisoformat(raw)
        except ValueError:
            return Response(
                error_envelope(
                    code="validation_error",
                    message="date must be YYYY-MM-DD",
                    request_id=rid,
                ),
                status=status.HTTP_400_BAD_REQUEST,
            )

    data = build_day_report(tenant=tenant, day=day)
    # Serialize Decimals as strings for JSON stability
    payload = {
        **data,
        "sales_total": str(data["sales_total"]),
        "tax_total": str(data["tax_total"]),
        "subtotal": str(data["subtotal"]),
        "payments_total": str(data["payments_total"]),
        "payments_by_method": {
            k: str(v) for k, v in data["payments_by_method"].items()
        },
        "top_items": [
            {
                "name": row["name"],
                "quantity": str(row["quantity"]),
                "revenue": str(row["revenue"]),
            }
            for row in data["top_items"]
        ],
    }
    return Response(envelope(data=payload, request_id=rid))
