"""Expenses book HTTP API — docs/v2/types/expenses.md § Endpoints.

Every route is gated by ``expenses.book`` through ``apps.core.module_gates.ROUTE_MODULES``.
"""
from __future__ import annotations

from django.http import HttpResponse
from rest_framework import status
from rest_framework.decorators import api_view, content_negotiation_class, permission_classes
from rest_framework.negotiation import DefaultContentNegotiation
from rest_framework.response import Response

from apps.audit.services import audit_request
from apps.core.exceptions import envelope, error_envelope
from apps.core.pagination import PaginationError, paginate
from apps.expenses import services
from apps.expenses.models import Expense
from apps.expenses.permissions import CanDoSalary, CanManageExpenses, CanWriteExpenses, TypesPermission
from apps.expenses.services import ExpenseError, Viewer
from apps.sync.idempotency import idempotent


def _rid(request):
    return getattr(request, "request_id", None)


def _fail(request, exc: ExpenseError) -> Response:
    details = {exc.field: str(exc)} if exc.field else None
    return Response(
        error_envelope(code=exc.code, message=str(exc), details=details, request_id=_rid(request)),
        status=exc.http,
    )


def _ok(request, data, *, http=status.HTTP_200_OK, meta=None) -> Response:
    return Response(envelope(data=data, request_id=_rid(request), meta=meta), status=http)


def _branch_payload(branch) -> dict | None:
    if branch is None:
        return None
    return {"id": str(branch.id), "code": branch.code, "name": branch.name}


class _JsonOrCsv(DefaultContentNegotiation):
    """JSON, or the CSV attachment for ``format=csv`` whatever ``Accept`` says."""

    def select_renderer(self, request, renderers, format_suffix=None):
        return renderers[0], renderers[0].media_type


# --- settings / types ----------------------------------------------------------------------

@api_view(["GET"])
@permission_classes([CanWriteExpenses])
def settings_view(request):
    tenant, branch = request.tenant, getattr(request, "branch", None)
    viewer = Viewer.of(request.user)
    services.ensure_default_types(tenant)
    day_close_on = tenant.has_feature(services.DAY_CLOSE_MODULE)
    session = None
    if day_close_on and branch is not None:
        from apps.cashdesk.services import current_session

        session = current_session(tenant, branch)
    return _ok(
        request,
        {
            "voucher_print": services.get_settings(tenant).voucher_print,
            "currency_code": tenant.currency_code or "INR",
            "timezone": tenant.timezone or "Asia/Kolkata",
            "today": services.shop_today(tenant).isoformat(),
            "max_amount": str(services.MAX_AMOUNT),
            "methods": list(Expense.Method.values),
            "cashier_days": services.CASHIER_DAYS,
            "day_close": {
                "on": day_close_on,
                "till_open": session is not None,
                "session_id": str(session.id) if session else None,
            },
            "permissions": {"write": True, "manage": viewer.manage, "salary": viewer.salary},
            "branch": _branch_payload(branch),
        },
    )


@api_view(["GET", "POST"])
@permission_classes([TypesPermission])
def types_view(request):
    tenant = request.tenant
    viewer = Viewer.of(request.user)
    if request.method == "GET":
        include = str(request.query_params.get("include_inactive") or "") in ("1", "true")
        rows = services.list_types(tenant, viewer, include_inactive=include)
        return _ok(request, [services.type_payload(t) for t in rows])
    body = request.data if isinstance(request.data, dict) else {}
    try:
        t = services.create_type(tenant, data=body)
    except ExpenseError as exc:
        return _fail(request, exc)
    audit_request(
        request, action="expense_type.create", object_type="ExpenseType", object_id=str(t.id),
        payload={"name": t.name, "name_ml": t.name_ml},
    )
    return _ok(request, services.type_payload(t), http=status.HTTP_201_CREATED)


@api_view(["PATCH"])
@permission_classes([TypesPermission])
def type_detail_view(request, type_id):
    body = request.data if isinstance(request.data, dict) else {}
    try:
        t, before, after = services.update_type(request.tenant, Viewer.of(request.user), type_id, data=body)
    except ExpenseError as exc:
        return _fail(request, exc)
    audit_request(
        request, action="expense_type.update", object_type="ExpenseType", object_id=str(t.id),
        payload={"name": t.name}, before=before, after=after, only_if_changed=True,
    )
    return _ok(request, after)


# --- entries ------------------------------------------------------------------------------------

@api_view(["GET", "POST"])
@permission_classes([CanWriteExpenses])
@idempotent
def expenses_view(request):
    tenant, branch = request.tenant, getattr(request, "branch", None)
    viewer = Viewer.of(request.user)
    if request.method == "GET":
        try:
            qs, meta = services.list_filter(tenant, viewer, branch, request.query_params)
            rows, page_meta = paginate(qs, request.query_params, cap=services.LIST_CAP)
        except ExpenseError as exc:
            return _fail(request, exc)
        except PaginationError as exc:
            return _fail(request, ExpenseError(str(exc)))
        return _ok(
            request,
            [services.expense_payload(tenant, e, viewer) for e in rows],
            meta={**meta, **page_meta},
        )

    body = request.data if isinstance(request.data, dict) else {}
    try:
        expense, created = services.create_expense(tenant=tenant, branch=branch, viewer=viewer, data=body)
    except ExpenseError as exc:
        return _fail(request, exc)
    if not created:
        e = services.get_visible(tenant, Viewer(user=request.user, manage=True, salary=True), None, expense.pk)
        return _ok(
            request,
            {
                "expense": services.expense_payload(tenant, e, viewer),
                "voucher_print": None,
                "voucher": services.voucher_payload(tenant, e),
            },
            meta={"replayed": True},
        )
    audit_request(
        request, action="expense.create", object_type="Expense", object_id=str(expense.id),
        payload={
            "number": expense.number,
            "type": expense.type_name,
            "amount": str(expense.amount),
            "method": expense.method,
            "paid_to": expense.paid_to,
            "is_salary": expense.is_salary,
            "staff_id": str(expense.staff_id) if expense.staff_id else "",
            "salary_month": services.month_text(expense.salary_month),
            "branch": expense.branch.code,
            "in_till": bool(expense.cash_session_id),
        },
    )
    printed = services.voucher_print(tenant, expense, switch_needed=True)
    return _ok(
        request,
        {
            "expense": services.expense_payload(tenant, expense, viewer),
            "voucher_print": printed,
            "voucher": services.voucher_payload(tenant, expense),
        },
        http=status.HTTP_201_CREATED,
    )


def _one(request, expense_id):
    return services.get_visible(
        request.tenant, Viewer.of(request.user), getattr(request, "branch", None), expense_id
    )


@api_view(["GET"])
@permission_classes([CanWriteExpenses])
def expense_detail_view(request, expense_id):
    try:
        e = _one(request, expense_id)
    except ExpenseError as exc:
        return _fail(request, exc)
    return _ok(request, services.expense_payload(request.tenant, e, Viewer.of(request.user)))


@api_view(["POST"])
@permission_classes([CanWriteExpenses])
@idempotent
def expense_cancel_view(request, expense_id):
    body = request.data if isinstance(request.data, dict) else {}
    viewer = Viewer.of(request.user)
    try:
        e = services.cancel_expense(
            tenant=request.tenant, branch=getattr(request, "branch", None), viewer=viewer,
            expense_id=expense_id, reason=body.get("reason"),
        )
    except ExpenseError as exc:
        return _fail(request, exc)
    audit_request(
        request, action="expense.cancel", object_type="Expense", object_id=str(e.id),
        payload={
            "number": e.number,
            "type": e.type_name,
            "amount": str(e.amount),
            "method": e.method,
            "reason": e.cancel_reason,
            "is_salary": e.is_salary,
            "staff_id": str(e.staff_id) if e.staff_id else "",
            "till_status": e.cash_session.status if e.cash_session_id else "",
        },
    )
    return _ok(request, services.expense_payload(request.tenant, e, viewer))


@api_view(["GET"])
@permission_classes([CanWriteExpenses])
def expense_voucher_view(request, expense_id):
    try:
        e = _one(request, expense_id)
    except ExpenseError as exc:
        return _fail(request, exc)
    return _ok(request, services.voucher_payload(request.tenant, e))


@api_view(["POST"])
@permission_classes([CanWriteExpenses])
def expense_print_view(request, expense_id):
    try:
        e = _one(request, expense_id)
    except ExpenseError as exc:
        return _fail(request, exc)
    printed = services.voucher_print(request.tenant, e, switch_needed=False, is_copy=True)
    return _ok(
        request,
        {"voucher_print": printed, "voucher": services.voucher_payload(request.tenant, e, is_copy=True)},
    )


@api_view(["GET"])
@permission_classes([CanWriteExpenses])
def paid_to_view(request):
    try:
        rows = services.paid_to_suggestions(
            request.tenant, Viewer.of(request.user), getattr(request, "branch", None), request.query_params
        )
    except ExpenseError as exc:
        return _fail(request, exc)
    return _ok(request, rows)


# --- report / salary -----------------------------------------------------------------------------

@api_view(["GET"])
@permission_classes([CanManageExpenses])
@content_negotiation_class(_JsonOrCsv)
def report_view(request):
    tenant = request.tenant
    fmt = (request.query_params.get("format") or "").strip().lower()
    try:
        if fmt and fmt != "csv":
            raise ExpenseError("format must be csv", field="format")
        report = services.build_report(tenant, Viewer.of(request.user), request.query_params)
    except ExpenseError as exc:
        return _fail(request, exc)
    qs = report.pop("_qs")
    if fmt != "csv":
        return _ok(request, report)
    response = HttpResponse(services.report_csv(tenant, qs), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = (
        f'attachment; filename="expenses-{report["date_from"]}-to-{report["date_to"]}.csv"'
    )
    return response


@api_view(["GET"])
@permission_classes([CanDoSalary])
def salary_sheet_view(request):
    tenant = request.tenant
    raw = request.query_params.get("month")
    try:
        month = services.parse_month(raw) if raw else services.shop_today(tenant).replace(day=1)
    except ExpenseError as exc:
        return _fail(request, exc)
    return _ok(request, services.salary_sheet(tenant, month))


@api_view(["PUT"])
@permission_classes([CanDoSalary])
def salary_detail_view(request, user_id):
    tenant = request.tenant
    body = request.data if isinstance(request.data, dict) else {}
    if "monthly_amount" not in body:
        return _fail(request, ExpenseError("monthly_amount is required", field="monthly_amount"))
    try:
        user, before, after = services.set_salary(tenant, request.user, user_id, body.get("monthly_amount"))
    except ExpenseError as exc:
        return _fail(request, exc)
    if before != after:
        audit_request(
            request, action="staff.salary_set", object_type="User", object_id=str(user.id),
            payload={"staff_id": str(user.id), "staff_name": user.login_name,
                     "before": before, "after": after},
        )
    month = services.shop_today(tenant).replace(day=1)
    return _ok(request, services.sheet_row_for(tenant, user, month))
