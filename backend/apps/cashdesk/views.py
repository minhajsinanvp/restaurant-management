"""Day close HTTP API — docs/v2/types/day-close.md."""
from __future__ import annotations

from datetime import date
from uuid import UUID

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.audit.services import audit_request
from apps.cashdesk import services
from apps.cashdesk.models import ZReport
from apps.core.business_day import day_end_hour
from apps.cashdesk.serializers import (
    CashMovementSerializer,
    CashSessionSerializer,
    CloseSessionSerializer,
    MovementCreateSerializer,
    OpenSessionSerializer,
    ZReportListSerializer,
    ZReportSerializer,
)
from apps.core.approvals import Approval, consume_manager_approval
from apps.core.exceptions import envelope, error_envelope
from apps.core.permissions import tenant_permission
from apps.core.roles import Cap, user_has

# Till work = anyone who can bill (cashier, manager, owner; waiter when allowed to bill).
TILL = tenant_permission(read=Cap.BILLING_WRITE, write=Cap.BILLING_WRITE)
REPORTS = tenant_permission(read=Cap.REPORTING_READ)


def _err(code: str, message: str, rid, http=status.HTTP_400_BAD_REQUEST, details=None):
    return Response(error_envelope(code=code, message=message, details=details, request_id=rid), status=http)


def _ctx(request):
    tenant = getattr(request, "tenant", None)
    branch = getattr(request, "branch", None)
    return tenant, branch, getattr(request, "request_id", None)


def _is_manager(request) -> bool:
    return user_has(request.user, Cap.REPORTING_READ)


def _session_data(session) -> dict:
    return CashSessionSerializer(session).data


def _x_report(request, session) -> dict:
    report = services.build_report(session, kind="x")
    if not _is_manager(request):
        # Blind count: cashiers never see expected cash before they count.
        report["cash"] = {**report["cash"], "expected_cash": None}
        report["cash_hidden"] = True
    return report


@api_view(["GET"])
@permission_classes([TILL])
def current(request):
    tenant, branch, rid = _ctx(request)
    if tenant is None or branch is None:
        return _err("tenant_required", "X-Tenant-Slug header required", rid)
    session = services.current_session(tenant, branch)
    return Response(
        envelope(
            data={
                "session": _session_data(session) if session else None,
                "business_date_today": services.business_date_for(tenant).isoformat(),
                "day_cutoff_hour": day_end_hour(tenant),
                "branch": {"id": str(branch.id), "code": branch.code, "name": branch.name},
            },
            request_id=rid,
        )
    )


@api_view(["POST"])
@permission_classes([TILL])
def open_session(request):
    tenant, branch, rid = _ctx(request)
    if tenant is None or branch is None:
        return _err("tenant_required", "X-Tenant-Slug header required", rid)
    ser = OpenSessionSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        session = services.open_session(
            tenant=tenant, branch=branch, user=request.user, **ser.validated_data
        )
    except ValueError as exc:
        return _err("cashdesk_error", str(exc), rid, status.HTTP_409_CONFLICT)
    audit_request(
        request, action="cashdesk.session.open", object_type="CashSession", object_id=session.id,
        payload={
            "branch": branch.code,
            "business_date": session.business_date.isoformat(),
            "opening_float": str(session.opening_float),
        },
    )
    return Response(envelope(data=_session_data(session), request_id=rid), status=status.HTTP_201_CREATED)


def _require_open(request):
    tenant, branch, rid = _ctx(request)
    if tenant is None or branch is None:
        return None, _err("tenant_required", "X-Tenant-Slug header required", rid)
    session = services.current_session(tenant, branch)
    if session is None:
        return None, _err("no_open_session", "No till session is open. Open the day first.", rid,
                          status.HTTP_404_NOT_FOUND)
    return session, None


@api_view(["POST"])
@permission_classes([TILL])
def movements(request):
    session, err = _require_open(request)
    if err:
        return err
    tenant, _, rid = _ctx(request)
    ser = MovementCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        mv = services.add_movement(tenant=tenant, session=session, user=request.user, **ser.validated_data)
    except ValueError as exc:
        return _err("cashdesk_error", str(exc), rid)
    audit_request(
        request, action=f"cashdesk.{mv.kind}", object_type="CashMovement", object_id=mv.id,
        payload={"session_id": str(session.id), "amount": str(mv.amount), "reason": mv.reason},
    )
    return Response(envelope(data=CashMovementSerializer(mv).data, request_id=rid), status=status.HTTP_201_CREATED)


@api_view(["GET"])
@permission_classes([TILL])
def x_report(request):
    session, err = _require_open(request)
    if err:
        return err
    _, _, rid = _ctx(request)
    return Response(envelope(data=_x_report(request, session), request_id=rid))


@api_view(["POST"])
@permission_classes([TILL])
def close(request):
    session, err = _require_open(request)
    if err:
        return err
    tenant, _, rid = _ctx(request)
    ser = CloseSessionSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    data = ser.validated_data

    force = bool(data.get("force"))
    force_approver = None
    if force:
        if not _is_manager(request):
            return _err("role_forbidden", "Only an owner or manager can close the day with open bills.",
                        rid, status.HTTP_403_FORBIDDEN)
        force_approver = request.user

    # Blind count: compare after the cashier commits a number. Over the threshold a
    # manager must approve (owners/managers self-approve; cashiers get 403
    # manager_approval_required and retry with X-Manager-Approval).
    try:
        _, variance = services.preview_close(session, data["counted_cash"])
    except ValueError as exc:
        return _err("cashdesk_error", str(exc), rid)
    bills = services.selectors.open_bills(tenant, session.branch)
    if bills and not force:
        return _err(
            "open_bills",
            f"{len(bills)} bill(s) still open — settle or discard them, or ask a manager to force-close.",
            rid, status.HTTP_409_CONFLICT, details={"open_bills": bills},
        )
    variance_approver = None
    if services.variance_needs_approval(variance):
        # Token must be bound to this cash session (manager-approval.md).
        variance_approver = consume_manager_approval(
            request, Approval.CASH_VARIANCE, object_id=str(session.id)
        )

    try:
        z = services.close_session(
            tenant=tenant,
            session=session,
            user=request.user,
            counted_cash=data["counted_cash"],
            denominations=data.get("denominations") or {},
            notes=data.get("notes", ""),
            variance_approver=variance_approver,
            force=force,
            force_reason=data.get("force_reason", ""),
            force_approver=force_approver,
        )
    except services.OpenBillsError as exc:
        return _err("open_bills", str(exc), rid, status.HTTP_409_CONFLICT, details={"open_bills": exc.bills})
    except services.VarianceApprovalNeeded:
        # Totals moved between preview and close (a payment landed) — count again.
        return _err("cashdesk_retry", "Sales changed while closing; please count again.", rid,
                    status.HTTP_409_CONFLICT)
    except ValueError as exc:
        return _err("cashdesk_error", str(exc), rid)

    close_info = z.snapshot.get("close", {})
    audit_request(
        request, action="cashdesk.session.close", object_type="CashSession", object_id=session.id,
        approver=z.session.variance_approved_by,
        payload={
            "z_number": z.number,
            "business_date": z.business_date.isoformat(),
            "expected_cash": close_info.get("expected_cash"),
            "counted_cash": close_info.get("counted_cash"),
            "variance": close_info.get("variance"),
            "force_closed": close_info.get("force_closed"),
            "force_close_reason": close_info.get("force_close_reason"),
        },
    )
    from apps.printjobs.services import enqueue_z_report_if_enabled

    enqueue_z_report_if_enabled(tenant=tenant, z_report=z)  # print agent slip
    return Response(envelope(data=ZReportSerializer(z).data, request_id=rid), status=status.HTTP_201_CREATED)


@api_view(["GET"])
@permission_classes([REPORTS])
def z_reports(request):
    tenant, _, rid = _ctx(request)
    if tenant is None:
        return _err("tenant_required", "X-Tenant-Slug header required", rid)
    qs = ZReport.objects.for_tenant(tenant).select_related("branch", "session")
    q = request.query_params
    branch = (q.get("branch") or "").strip()
    if branch and branch != "all":
        try:
            qs = qs.filter(branch_id=UUID(branch))
        except ValueError:
            qs = qs.filter(branch__code=branch)
    try:
        if q.get("from"):
            qs = qs.filter(business_date__gte=date.fromisoformat(q["from"]))
        if q.get("to"):
            qs = qs.filter(business_date__lte=date.fromisoformat(q["to"]))
    except ValueError:
        return _err("validation_error", "from/to must be YYYY-MM-DD", rid)
    try:
        page = max(1, int(q.get("page") or 1))
        page_size = min(max(1, int(q.get("page_size") or 30)), 100)
    except ValueError:
        page, page_size = 1, 30
    total = qs.count()
    rows = qs.order_by("-business_date", "-number")[(page - 1) * page_size : page * page_size]
    return Response(
        envelope(
            data=ZReportListSerializer(rows, many=True).data,
            request_id=rid,
            meta={"page": page, "page_size": page_size, "total": total},
        )
    )


@api_view(["GET"])
@permission_classes([REPORTS])
def z_report_detail(request, report_id):
    tenant, _, rid = _ctx(request)
    if tenant is None:
        return _err("tenant_required", "X-Tenant-Slug header required", rid)
    z = ZReport.objects.for_tenant(tenant).select_related("branch", "session").filter(pk=report_id).first()
    if z is None:
        return _err("not_found", "Z report not found", rid, status.HTTP_404_NOT_FOUND)
    return Response(envelope(data=ZReportSerializer(z).data, request_id=rid))
