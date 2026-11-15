from __future__ import annotations

from datetime import date

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.core.exceptions import envelope, error_envelope
from apps.reporting.services import build_day_report, resolve_report_branch
from apps.reporting.staff_sales import (
    build_my_day,
    build_staff_report,
    serialize_my_day,
    serialize_staff_report,
)
from apps.core.permissions import tenant_permission
from apps.core.roles import Cap, user_has
from apps.core.staff_attribution import acting_staff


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
    extra = {}
    if "shift_hours" in data:  # Shifts switch on (plan-modules.md)
        extra["shift_hours"] = str(data["shift_hours"])
    return {
        **data,
        **extra,
        "sales_total": str(data["sales_total"]),
        "tax_total": str(data["tax_total"]),
        "subtotal": str(data["subtotal"]),
        "payments_total": str(data["payments_total"]),
        "tips_total": str(data["tips_total"]),
        "voids_qty": str(data["voids_qty"]),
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
        # reporting.md 2026-10-24: money and quantities as strings, like every other key.
        "avg_bill": str(data["avg_bill"]),
        "by_hour": [
            {"hour": r["hour"], "bills": r["bills"], "sales": str(r["sales"])}
            for r in data["by_hour"]
        ],
        "slow_items": [
            {**r, "quantity": str(r["quantity"]), "revenue": str(r["revenue"])}
            for r in data["slow_items"]
        ],
        "compare": {
            **data["compare"],
            "sales_total": str(data["compare"]["sales_total"]),
            "avg_bill": str(data["compare"]["avg_bill"]),
        },
        # reporting.md 2026-10-30: Reports fact cards and money bars.
        "top_items_by_revenue": [
            {
                "name": row["name"],
                "quantity": str(row["quantity"]),
                "revenue": str(row["revenue"]),
            }
            for row in data["top_items_by_revenue"]
        ],
        "items_sold": {k: str(v) for k, v in data["items_sold"].items()},
        "unsold_items_count": data["unsold_items_count"],
        # reporting.md 2026-11-15: printed sales statement.
        "discount_total": str(data["discount_total"]),
        "item_sales": [
            {
                "name": row["name"],
                "quantity": str(row["quantity"]),
                "revenue": str(row["revenue"]),
            }
            for row in data["item_sales"]
        ],
    }


def _auth_required(request, rid):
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


def _validation_error(message: str, rid):
    return Response(
        error_envelope(code="validation_error", message=message, request_id=rid),
        status=status.HTTP_400_BAD_REQUEST,
    )


def _period_and_branch(request, tenant, rid):
    """``date`` / ``from`` / ``to`` / ``branch`` (reporting.md) → (kwargs, error)."""
    day, day_err = _parse_day(request.query_params.get("date"), field="date", rid=rid)
    if day_err:
        return None, day_err
    date_from, from_err = _parse_day(
        request.query_params.get("from"), field="from", rid=rid
    )
    if from_err:
        return None, from_err
    date_to, to_err = _parse_day(request.query_params.get("to"), field="to", rid=rid)
    if to_err:
        return None, to_err
    try:
        branch = resolve_report_branch(
            tenant=tenant, branch_param=request.query_params.get("branch")
        )
    except ValueError as exc:
        return None, _validation_error(str(exc), rid)
    return {"day": day, "date_from": date_from, "date_to": date_to, "branch": branch}, None


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.REPORTING_READ, write=Cap.REPORTING_READ)])
def day_report(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _auth_required(request, rid)
    if auth_err:
        return auth_err
    params, err = _period_and_branch(request, tenant, rid)
    if err:
        return err
    try:
        data = build_day_report(
            tenant=tenant,
            include_salary_expenses=user_has(request.user, Cap.EXPENSES_SALARY),
            **params,
        )
    except ValueError as exc:
        return _validation_error(str(exc), rid)

    return Response(envelope(data=_serialize_report(data), request_id=rid))


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.REPORTING_READ, write=Cap.REPORTING_READ)])
def open_orders_report(request):
    """Admin → Open orders: the orders behind the day report's ``open_orders``, oldest first
    (reporting.md § Open orders list). ``?branch=`` only."""
    from apps.reporting.open_orders import OPEN_ORDERS_LIST_CAP, open_orders_list

    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _auth_required(request, rid)
    if auth_err:
        return auth_err
    try:
        branch = resolve_report_branch(tenant=tenant, branch_param=request.query_params.get("branch"))
    except ValueError as exc:
        return _validation_error(str(exc), rid)
    rows, count = open_orders_list(tenant, branch)
    return Response(
        envelope(data=rows, request_id=rid, meta={"count": count, "limit": OPEN_ORDERS_LIST_CAP})
    )


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.REPORTING_READ, write=Cap.REPORTING_READ)])
def orders_history_report(request):
    """Admin → Orders → All orders: the period's orders as cards, newest first, with counts
    and a summary (reporting.md § Orders history). Day-report period / branch params plus
    ``state`` / ``kind`` / ``taken_by`` / ``limit`` / ``offset``."""
    from apps.core.pagination import page_params
    from apps.reporting.orders_history import (
        DEFAULT_LIMIT,
        MAX_LIMIT,
        build_orders_history,
        parse_orders_history_filters,
        serialize_orders_history,
    )

    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _auth_required(request, rid)
    if auth_err:
        return auth_err
    params, err = _period_and_branch(request, tenant, rid)
    if err:
        return err
    try:
        filters = parse_orders_history_filters(request.query_params, request=request)
        limit, offset = page_params(
            request.query_params, default_limit=DEFAULT_LIMIT, max_limit=MAX_LIMIT
        ) or (DEFAULT_LIMIT, 0)
        data = build_orders_history(
            tenant=tenant, **params, **filters, limit=limit, offset=offset
        )
    except ValueError as exc:  # PaginationError is a ValueError
        return _validation_error(str(exc), rid)
    rows, meta = serialize_orders_history(data)
    return Response(envelope(data=rows, request_id=rid, meta=meta))


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.REPORTING_READ, write=Cap.REPORTING_READ)])
def item_profit_report(request):
    """Profit per item and size (reporting.md § Item profit); day-report params and rights."""
    from apps.reporting.item_profit import (
        build_item_profit_report,
        serialize_item_profit_report,
    )

    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _auth_required(request, rid)
    if auth_err:
        return auth_err
    params, err = _period_and_branch(request, tenant, rid)
    if err:
        return err
    try:
        data = build_item_profit_report(tenant=tenant, **params)
    except ValueError as exc:
        return _validation_error(str(exc), rid)
    return Response(envelope(data=serialize_item_profit_report(data), request_id=rid))


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.REPORTING_READ, write=Cap.REPORTING_READ)])
def staff_report(request):
    """Per-staff orders, sales and money collected (staff-sales.md); day-report params."""
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _auth_required(request, rid)
    if auth_err:
        return auth_err
    params, err = _period_and_branch(request, tenant, rid)
    if err:
        return err
    try:
        data = build_staff_report(tenant=tenant, **params)
    except ValueError as exc:
        return _validation_error(str(exc), rid)
    return Response(envelope(data=serialize_staff_report(data), request_id=rid))


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.REPORTING_READ, write=Cap.REPORTING_READ)])
def promoted_report(request):
    """Plates of promoted dishes per person (promote-item.md § Report); day-report params."""
    from apps.reporting.promoted_items import build_promoted_report

    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _auth_required(request, rid)
    if auth_err:
        return auth_err
    params, err = _period_and_branch(request, tenant, rid)
    if err:
        return err
    try:
        data = build_promoted_report(tenant=tenant, **params)
    except ValueError as exc:
        return _validation_error(str(exc), rid)
    return Response(envelope(data=data, request_id=rid))


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.ORDERS_READ, write=Cap.ORDERS_READ)])
def staff_my_day(request):
    """The caller's own row for today, all branches (staff-sales.md § My day)."""
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _auth_required(request, rid)
    if auth_err:
        return auth_err
    me = acting_staff(request)
    if me is None:
        return Response(
            error_envelope(
                code="auth_required", message="Staff login required", request_id=rid
            ),
            status=status.HTTP_401_UNAUTHORIZED,
        )
    data = build_my_day(tenant=tenant, user=me)
    return Response(envelope(data=serialize_my_day(data), request_id=rid))


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.REPORTING_READ, write=Cap.REPORTING_READ)])
def service_speed_report(request):
    """Table time and kitchen time (service-speed.md § 3); day-report params and rights."""
    from apps.reporting.service_speed import (
        build_service_speed_report,
        serialize_service_speed_report,
    )

    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _auth_required(request, rid)
    if auth_err:
        return auth_err
    params, err = _period_and_branch(request, tenant, rid)
    if err:
        return err
    try:
        data = build_service_speed_report(tenant=tenant, **params)
    except ValueError as exc:
        return _validation_error(str(exc), rid)
    return Response(envelope(data=serialize_service_speed_report(data), request_id=rid))


@api_view(["POST"])
@permission_classes([tenant_permission(read=Cap.REPORTING_READ, write=Cap.REPORTING_READ)])
def statement_print(request):
    """Reports › Print › Print on bill printer (reporting.md § Print on bill printer): queue the
    web's sales statement sheet on the request branch's bill printer (print app >= 1.3.0)."""
    from apps.core.branch_services import ensure_default_branch
    from apps.printjobs import services as print_services
    from apps.reporting.statement_print import StatementError, clean_statement

    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _auth_required(request, rid)
    if auth_err:
        return auth_err
    try:
        payload = clean_statement(request.data)
    except StatementError as exc:
        return Response(
            error_envelope(
                code="validation_error", message=str(exc), details={exc.field: str(exc)}, request_id=rid
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    branch = getattr(request, "branch", None) or ensure_default_branch(tenant=tenant)
    job, state, reason = print_services.enqueue_sales_statement(
        tenant=tenant, branch_id=branch.id if branch else None, payload=payload
    )
    return Response(
        envelope(
            data={
                "status": state,
                "reason": reason,
                "job_id": str(job.id) if job else None,
                "min_print_app": ".".join(map(str, print_services.SALES_STATEMENT_AGENT_VERSION)),
            },
            request_id=rid,
        ),
        status=status.HTTP_201_CREATED if job else status.HTTP_200_OK,
    )
