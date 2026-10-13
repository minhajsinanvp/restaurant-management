from __future__ import annotations

from datetime import date

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.core.exceptions import envelope, error_envelope
from apps.reporting.services import build_day_report, resolve_report_branch
from apps.core.permissions import tenant_permission
from apps.core.roles import Cap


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


def _parse_day(raw: str | None, *, field: str, rid):
    if not raw:
        return None, None
    try:
        return date.fromisoformat(raw), None
    except ValueError:
        return None, Response(
            error_envelope(
                code="validation_error",
                message=f"{field} must be YYYY-MM-DD",
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )


def _serialize_report(data: dict) -> dict:
    return {
        **data,
        "sales_total": str(data["sales_total"]),
        "tax_total": str(data["tax_total"]),
        "subtotal": str(data["subtotal"]),
        "payments_total": str(data["payments_total"]),
        "tips_total": str(data["tips_total"]),
        "voids_qty": str(data["voids_qty"]),
        "shift_hours": str(data["shift_hours"]),
        "payments_by_method": {
            k: str(v) for k, v in data["payments_by_method"].items()
        },
        "credit_notes_total": str(data["credit_notes_total"]),
        "credit_notes_tax_total": str(data["credit_notes_tax_total"]),
        "net_sales_total": str(data["net_sales_total"]),
        "net_tax_total": str(data["net_tax_total"]),
        "refunds_by_method": {k: str(v) for k, v in data["refunds_by_method"].items()},
        "top_items": [
            {
                "name": row["name"],
                "quantity": str(row["quantity"]),
                "revenue": str(row["revenue"]),
            }
            for row in data["top_items"]
        ],
    }


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.REPORTING_READ, write=Cap.REPORTING_READ)])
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

    day, day_err = _parse_day(request.query_params.get("date"), field="date", rid=rid)
    if day_err:
        return day_err
    date_from, from_err = _parse_day(
        request.query_params.get("from"), field="from", rid=rid
    )
    if from_err:
        return from_err
    date_to, to_err = _parse_day(request.query_params.get("to"), field="to", rid=rid)
    if to_err:
        return to_err

    try:
        branch = resolve_report_branch(
            tenant=tenant, branch_param=request.query_params.get("branch")
        )
        data = build_day_report(
            tenant=tenant,
            day=day,
            date_from=date_from,
            date_to=date_to,
            branch=branch,
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="validation_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )

    return Response(envelope(data=_serialize_report(data), request_id=rid))
