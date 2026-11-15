"""Payroll HTTP API — docs/v2/types/payroll.md § API.

Every route needs ``Cap.PAYROLL_MANAGE`` (owner only) and is gated by ``hr.payroll`` through
``apps.core.module_gates.ROUTE_MODULES`` (module off → 403 ``feature_disabled``).
"""
from __future__ import annotations

from django.http import HttpResponse
from rest_framework import status
from rest_framework.decorators import api_view, content_negotiation_class, permission_classes
from rest_framework.negotiation import DefaultContentNegotiation
from rest_framework.response import Response

from apps.audit.services import audit_request
from apps.core.exceptions import envelope, error_envelope
from apps.core.permissions import tenant_permission
from apps.core.roles import Cap
from apps.expenses import services as exp
from apps.payroll import services
from apps.payroll.services import PayrollError
from apps.sync.idempotency import idempotent

CanManagePayroll = tenant_permission(read=Cap.PAYROLL_MANAGE, write=Cap.PAYROLL_MANAGE)


def _rid(request):
    return getattr(request, "request_id", None)


def _fail(request, exc: PayrollError) -> Response:
    details = {exc.field: str(exc)} if exc.field else None
    return Response(
        error_envelope(code=exc.code, message=str(exc), details=details, request_id=_rid(request)),
        status=exc.http,
    )


def _ok(request, data, *, http=status.HTTP_200_OK, meta=None) -> Response:
    return Response(envelope(data=data, request_id=_rid(request), meta=meta), status=http)


def _body(request) -> dict:
    return request.data if isinstance(request.data, dict) else {}


class _JsonOrCsv(DefaultContentNegotiation):
    """JSON, or the CSV attachment for ``format=csv`` whatever ``Accept`` says."""

    def select_renderer(self, request, renderers, format_suffix=None):
        return renderers[0], renderers[0].media_type


@api_view(["GET"])
@permission_classes([CanManagePayroll])
def staff_view(request):
    return _ok(request, services.list_staff(request.tenant))


@api_view(["POST"])
@permission_classes([CanManagePayroll])
def rates_view(request):
    tenant = request.tenant
    try:
        rate, created, before = services.set_rate(tenant, request.user, _body(request))
    except PayrollError as exc:
        return _fail(request, exc)
    audit_request(
        request, action="payroll.rate.set", object_type="PayRate", object_id=str(rate.id),
        payload={
            "staff": str(rate.user_id),
            "staff_name": exp.display_name(rate.user),
            "pay_type": rate.pay_type,
            "amount": str(rate.amount),
            "effective_from": rate.effective_from.isoformat(),
            "before": before,
        },
    )
    return _ok(request, services.rate_payload(rate), http=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


@api_view(["DELETE"])
@permission_classes([CanManagePayroll])
def rate_detail_view(request, rate_id):
    try:
        gone = services.delete_rate(request.tenant, request.user, rate_id)
    except PayrollError as exc:
        return _fail(request, exc)
    audit_request(
        request, action="payroll.rate.delete", object_type="PayRate", object_id=str(gone.id),
        payload={
            "staff": str(gone.user_id),
            "staff_name": exp.display_name(gone.user),
            "pay_type": gone.pay_type,
            "amount": str(gone.amount),
            "effective_from": gone.effective_from.isoformat(),
        },
    )
    return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(["GET"])
@permission_classes([CanManagePayroll])
@content_negotiation_class(_JsonOrCsv)
def sheet_view(request):
    tenant = request.tenant
    fmt = (request.query_params.get("format") or "").strip().lower()
    try:
        if fmt and fmt != "csv":
            raise PayrollError("format must be csv", field="format")
        month = services.sheet_month(tenant, request.query_params.get("month"))
    except PayrollError as exc:
        return _fail(request, exc)
    sheet = services.build_sheet(tenant, month)
    if fmt != "csv":
        return _ok(request, sheet)
    response = HttpResponse(services.sheet_csv(sheet), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="salary-sheet-{sheet["month"]}.csv"'
    return response


@api_view(["POST"])
@permission_classes([CanManagePayroll])
def adjustments_view(request):
    try:
        adj = services.add_adjustment(request.tenant, request.user, _body(request))
    except PayrollError as exc:
        return _fail(request, exc)
    audit_request(
        request, action="payroll.adjustment.add", object_type="PayAdjustment", object_id=str(adj.id),
        payload={
            "staff": str(adj.user_id),
            "staff_name": exp.display_name(adj.user),
            "month": services.month_text(adj.month),
            "kind": adj.kind,
            "amount": str(adj.amount),
            "note": adj.note,
        },
    )
    return _ok(request, services.adjustment_payload(adj), http=status.HTTP_201_CREATED)


@api_view(["DELETE"])
@permission_classes([CanManagePayroll])
def adjustment_detail_view(request, adjustment_id):
    try:
        gone = services.delete_adjustment(request.tenant, adjustment_id)
    except PayrollError as exc:
        return _fail(request, exc)
    audit_request(
        request, action="payroll.adjustment.delete", object_type="PayAdjustment", object_id=str(gone.id),
        payload={
            "staff": str(gone.user_id),
            "staff_name": exp.display_name(gone.user),
            "month": services.month_text(gone.month),
            "kind": gone.kind,
            "amount": str(gone.amount),
            "note": gone.note,
        },
    )
    return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(["POST"])
@permission_classes([CanManagePayroll])
@idempotent
def pay_view(request):
    """Pay salary / an advance: one Expenses-book salary entry (works with Expenses off)."""
    tenant, branch = request.tenant, getattr(request, "branch", None)
    try:
        expense, created, month = services.pay(tenant, branch, request.user, _body(request))
    except PayrollError as exc:
        return _fail(request, exc)
    viewer = exp.Viewer(user=request.user, manage=True, salary=True)
    if created:
        # The same audit row as Expenses › add (payroll.md: no extra payroll row).
        audit_request(
            request, action="expense.create", object_type="Expense", object_id=str(expense.id),
            payload=exp.create_audit_payload(expense),
        )
        printed = exp.voucher_print(tenant, expense, switch_needed=True)
    else:
        expense = exp.get_visible(tenant, viewer, None, expense.pk)
        printed = None
    staff = expense.staff
    data = {
        "expense": exp.expense_payload(tenant, expense, viewer),
        "voucher_print": printed,
        "voucher": exp.voucher_payload(tenant, expense),
        "row": services.sheet_row(tenant, staff, month),
    }
    if not created:
        return _ok(request, data, meta={"replayed": True})
    return _ok(request, data, http=status.HTTP_201_CREATED)


def _month_or_fail(request, raw):
    try:
        return services.sheet_month(request.tenant, raw), None
    except PayrollError as exc:
        return None, _fail(request, exc)


@api_view(["POST"])
@permission_classes([CanManagePayroll])
def month_lock_view(request, month):
    when, err = _month_or_fail(request, month)
    if err:
        return err
    try:
        sheet = services.lock_month(request.tenant, request.user, when)
    except PayrollError as exc:
        return _fail(request, exc)
    audit_request(
        request, action="payroll.month.lock", object_type="PayrollMonth", object_id=sheet["month"],
        payload={"month": sheet["month"], "totals": sheet["totals"]},
    )
    return _ok(request, sheet)


@api_view(["POST"])
@permission_classes([CanManagePayroll])
def month_unlock_view(request, month):
    when, err = _month_or_fail(request, month)
    if err:
        return err
    try:
        sheet, reason = services.unlock_month(request.tenant, when, _body(request).get("reason"))
    except PayrollError as exc:
        return _fail(request, exc)
    audit_request(
        request, action="payroll.month.unlock", object_type="PayrollMonth", object_id=sheet["month"],
        payload={"month": sheet["month"], "reason": reason},
    )
    return _ok(request, sheet)


@api_view(["GET"])
@permission_classes([CanManagePayroll])
def payslip_view(request):
    tenant = request.tenant
    try:
        user = services.find_staff(tenant, request.query_params.get("staff_id"))
        month = services.sheet_month(tenant, request.query_params.get("month"))
    except PayrollError as exc:
        return _fail(request, exc)
    return _ok(request, services.payslip(tenant, getattr(request, "branch", None), user, month))
