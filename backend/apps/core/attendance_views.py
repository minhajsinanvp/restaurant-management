"""HTTP for staff-shifts.md § Staff app attendance, requests and admin fixes.

Staff: ``GET /shifts/my-days/``, ``POST /shifts/requests/``, ``POST /shifts/requests/<id>/cancel/``.
Owner / manager: ``GET /shifts/requests/``, approve / reject, ``POST /shifts/`` (via
``shift_views.shifts_list``), ``PATCH /shifts/<id>/``, remove / restore. Logic lives in
``attendance_fix``.
"""
from __future__ import annotations

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.core import attendance_fix as fix
from apps.core.exceptions import envelope, error_envelope
from apps.core.models import AttendanceRequest, Branch, User
from apps.core.permissions import IsTenantMember
from apps.core.roles import Cap, user_has
from apps.core.shift_services import _tenant_tz
from apps.core.shift_views import StaffShiftSerializer, _require_auth, _require_tenant

REQUEST_STATUSES = {s.value for s in AttendanceRequest.Status}


def _start(request):
    """(tenant, request_id, error response or None)."""
    tenant, err = _require_tenant(request)
    rid = getattr(request, "request_id", None)
    if err:
        return None, rid, err
    return tenant, rid, _require_auth(request, rid)


def _error(code: str, message: str, rid, http_status: int):
    return Response(error_envelope(code=code, message=message, request_id=rid), status=http_status)


def _fail(exc: fix.FixError, rid):
    return _error(exc.code, str(exc), rid, exc.http_status)


def _is_manager(user) -> bool:
    return user_has(user, Cap.STAFF_MANAGE)


def _forbidden(rid):
    return _error("forbidden", "Only the owner or a manager can change attendance", rid, status.HTTP_403_FORBIDDEN)


def _feature_off(rid):
    return _error("feature_off", "Attendance is not switched on for the staff app", rid, status.HTTP_403_FORBIDDEN)


def _body(request) -> dict:
    return request.data if isinstance(request.data, dict) else {}


def _shift_data(shift) -> dict:
    return StaffShiftSerializer(shift).data


# --- staff ---------------------------------------------------------------------------------


@api_view(["GET"])
@permission_classes([IsTenantMember])
def my_days(request):
    tenant, rid, err = _start(request)
    if err:
        return err
    if not fix.staff_app_on(tenant):
        return Response(envelope(data={"enabled": False}, request_id=rid))
    return Response(envelope(data=fix.my_days(tenant=tenant, user=request.user), request_id=rid))


@api_view(["GET", "POST"])
@permission_classes([IsTenantMember])
def requests_view(request):
    tenant, rid, err = _start(request)
    if err:
        return err
    tz = _tenant_tz(tenant)

    if request.method == "POST":
        if not fix.staff_app_on(tenant):
            return _feature_off(rid)
        try:
            req = fix.create_request(
                tenant=tenant, user=request.user, data=_body(request),
                branch=getattr(request, "branch", None), request_id=rid or "",
            )
        except fix.FixError as exc:
            return _fail(exc, rid)
        req = AttendanceRequest.objects.select_related("user", "decided_by").get(pk=req.pk)
        return Response(envelope(data=fix.request_row(req, tz), request_id=rid), status=status.HTTP_201_CREATED)

    wanted = (request.query_params.get("status") or "waiting").strip()
    if wanted != "all" and wanted not in REQUEST_STATUSES:
        return _error("validation_error", "status must be waiting, approved, rejected, cancelled or all", rid, 400)
    base = AttendanceRequest.objects.for_tenant(tenant)
    if not _is_manager(request.user):
        base = base.filter(user=request.user)
    qs = base if wanted == "all" else base.filter(status=wanted)
    qs = qs.select_related("user", "decided_by").order_by("-created_at")

    from apps.core.pagination import PaginationError, paginate

    try:
        rows, meta = paginate(qs, request.query_params, cap=100)
    except PaginationError as exc:
        return _error("validation_error", str(exc), rid, 400)
    meta = {**(meta or {}), "waiting": base.filter(status=AttendanceRequest.Status.WAITING).count()}
    return Response(envelope(data=[fix.request_row(r, tz) for r in rows], request_id=rid, meta=meta))


def _request_action(request, request_id, action):
    tenant, rid, err = _start(request)
    if err:
        return err
    body = _body(request)
    try:
        if action == "cancel":
            req = fix.cancel_request(tenant=tenant, user=request.user, request_pk=request_id, request_id=rid or "")
        else:
            if not _is_manager(request.user):
                return _error("forbidden", "Only the owner or a manager can approve requests", rid, 403)
            decide = fix.approve_request if action == "approve" else fix.reject_request
            req = decide(tenant=tenant, actor=request.user, request_pk=request_id, note=body.get("note"),
                         request_id=rid or "")
    except fix.FixError as exc:
        return _fail(exc, rid)
    req = AttendanceRequest.objects.select_related("user", "decided_by").get(pk=req.pk)
    return Response(envelope(data=fix.request_row(req, _tenant_tz(tenant)), request_id=rid))


@api_view(["POST"])
@permission_classes([IsTenantMember])
def request_cancel(request, request_id):
    return _request_action(request, request_id, "cancel")


@api_view(["POST"])
@permission_classes([IsTenantMember])
def request_approve(request, request_id):
    return _request_action(request, request_id, "approve")


@api_view(["POST"])
@permission_classes([IsTenantMember])
def request_reject(request, request_id):
    return _request_action(request, request_id, "reject")


# --- owner / manager -----------------------------------------------------------------------


def shift_add(request):
    """``POST /shifts/`` (called from ``shift_views.shifts_list``)."""
    tenant, rid, err = _start(request)
    if err:
        return err
    if not _is_manager(request.user):
        return _forbidden(rid)
    body = _body(request)
    user = branch = None
    if fix._is_uuid(body.get("user")):
        user = User.objects.filter(tenant=tenant, pk=body["user"]).first()
    if user is None:
        return _error("validation_error", "Pick a staff member", rid, 400)
    if body.get("branch"):
        branch = Branch.objects.filter(tenant=tenant, pk=body["branch"]).first() if fix._is_uuid(body["branch"]) else None
        if branch is None:
            return _error("validation_error", "Branch not found", rid, 400)
    try:
        shift = fix.add_shift(
            tenant=tenant, actor=request.user, user=user, day=fix.parse_day(body.get("date")),
            in_time=body.get("in_time"), out_time=body.get("out_time"), reason=body.get("reason"),
            branch=branch, request_id=rid or "",
        )
    except fix.FixError as exc:
        return _fail(exc, rid)
    return Response(envelope(data=_shift_data(shift), request_id=rid), status=status.HTTP_201_CREATED)


@api_view(["PATCH"])
@permission_classes([IsTenantMember])
def shift_detail(request, shift_id):
    tenant, rid, err = _start(request)
    if err:
        return err
    if not _is_manager(request.user):
        return _forbidden(rid)
    body = _body(request)
    try:
        shift = fix.edit_shift(
            tenant=tenant, actor=request.user, shift_id=shift_id, day=fix.parse_day(body.get("date")),
            in_time=body.get("in_time"), out_time=body.get("out_time"), reason=body.get("reason"),
            request_id=rid or "",
        )
    except fix.FixError as exc:
        return _fail(exc, rid)
    return Response(envelope(data=_shift_data(shift), request_id=rid))


@api_view(["POST"])
@permission_classes([IsTenantMember])
def shift_remove(request, shift_id):
    tenant, rid, err = _start(request)
    if err:
        return err
    if not _is_manager(request.user):
        return _forbidden(rid)
    try:
        shift = fix.remove_shift(
            tenant=tenant, actor=request.user, shift_id=shift_id, reason=_body(request).get("reason"),
            request_id=rid or "",
        )
    except fix.FixError as exc:
        return _fail(exc, rid)
    return Response(envelope(data=_shift_data(shift), request_id=rid))


@api_view(["POST"])
@permission_classes([IsTenantMember])
def shift_restore(request, shift_id):
    tenant, rid, err = _start(request)
    if err:
        return err
    if not _is_manager(request.user):
        return _forbidden(rid)
    try:
        shift = fix.restore_shift(tenant=tenant, actor=request.user, shift_id=shift_id, request_id=rid or "")
    except fix.FixError as exc:
        return _fail(exc, rid)
    return Response(envelope(data=_shift_data(shift), request_id=rid))
