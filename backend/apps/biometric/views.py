"""Shop API for attendance devices — docs/v2/types/biometric.md § Shop API.

Read = owner/manager (``Cap.SHIFTS_READ_ALL``), write = ``Cap.STAFF_MANAGE``; all need ``hr.biometric``.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Count, Q
from rest_framework import serializers, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission
from rest_framework.response import Response

from apps.audit.services import audit_request
from apps.biometric.models import AttendanceDevice, AttendanceEvent, DeviceCommand, StaffWorkHours
from apps.biometric.serializers import (
    AttendanceEventSerializer,
    AttendanceSettingsSerializer,
    CommandCreateSerializer,
    CommandSerializer,
    DeviceCreateSerializer,
    DevicePatchSerializer,
    DeviceRowSerializer,
    DeviceUserSerializer,
    StaffDeviceIdSerializer,
    StaffHoursSerializer,
)
from apps.biometric.services import (
    FEATURE_KEY,
    ConsentRequired,
    DeviceIdTaken,
    SerialTaken,
    active_consent_at,
    claim_device,
    consents_by_user,
    get_attendance_settings,
    queue_command,
    queue_push_staff,
    release_device,
    set_staff_work_hours,
    shop_tz,
    update_staff_biometric,
    work_hours_by_user,
)
from apps.core.exceptions import envelope, error_envelope
from apps.core.models import Branch, User
from apps.core.pagination import PaginationError, paginate
from apps.core.permissions import tenant_permission
from apps.core.roles import Cap

PENDING_COMMAND_STATES = [DeviceCommand.Status.QUEUED, DeviceCommand.Status.SENT]


class BiometricFeatureOff(PermissionDenied):
    default_detail = "Biometric attendance is not enabled for this shop."
    default_code = "feature_disabled"


class HasBiometricFeature(BasePermission):
    def has_permission(self, request, view) -> bool:
        tenant = getattr(request, "tenant", None)
        if tenant is not None and not tenant.has_feature(FEATURE_KEY):
            raise BiometricFeatureOff()
        return True


PERMS = [tenant_permission(read=Cap.SHIFTS_READ_ALL, write=Cap.STAFF_MANAGE), HasBiometricFeature]


def _rid(request):
    return getattr(request, "request_id", None)


def _error(request, code: str, message: str, http: int) -> Response:
    return Response(error_envelope(code=code, message=message, request_id=_rid(request)), status=http)


def _devices_qs(tenant):
    return (
        AttendanceDevice.objects.for_tenant(tenant)
        .select_related("branch", "profile")
        .annotate(pending_commands=Count("commands", filter=Q(commands__status__in=PENDING_COMMAND_STATES)))
    )


def _get_device(request, device_id):
    return _devices_qs(request.tenant).filter(pk=device_id).first()


def _get_branch(request, branch_id):
    if branch_id is None:
        return None, None
    branch = Branch.objects.filter(tenant=request.tenant, pk=branch_id, is_active=True).first()
    if branch is None:
        return None, _error(request, "not_found", "Branch not found", status.HTTP_404_NOT_FOUND)
    return branch, None


@api_view(["GET", "POST"])
@permission_classes(PERMS)
def devices(request):
    tenant = request.tenant
    if request.method == "GET":
        rows = _devices_qs(tenant).order_by("label", "serial_number")
        return Response(envelope(data=DeviceRowSerializer(rows, many=True).data, request_id=_rid(request)))

    ser = DeviceCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    branch, err = _get_branch(request, ser.validated_data.get("branch_id"))
    if err:
        return err
    try:
        device = claim_device(
            tenant=tenant,
            serial=ser.validated_data["serial_number"],
            label=ser.validated_data.get("label") or "",
            branch=branch,
            actor=request.user,
        )
    except SerialTaken as exc:
        return _error(request, "serial_taken", str(exc), status.HTTP_409_CONFLICT)
    except ValueError as exc:
        return _error(request, "validation_error", str(exc), status.HTTP_400_BAD_REQUEST)
    audit_request(
        request,
        action="biometric.device_add",
        object_type="AttendanceDevice",
        object_id=device.id,
        payload={"serial_number": device.serial_number, "label": device.label},
    )
    return Response(
        envelope(data=DeviceRowSerializer(_get_device(request, device.id)).data, request_id=_rid(request)),
        status=status.HTTP_201_CREATED,
    )


@api_view(["PATCH", "DELETE"])
@permission_classes(PERMS)
def device_detail(request, device_id):
    device = _get_device(request, device_id)
    if device is None:
        return _error(request, "not_found", "Device not found", status.HTTP_404_NOT_FOUND)

    if request.method == "DELETE":
        serial = device.serial_number
        release_device(device)
        audit_request(
            request,
            action="biometric.device_remove",
            object_type="AttendanceDevice",
            object_id=device_id,
            payload={"serial_number": serial},
        )
        return Response(envelope(data={"id": str(device_id), "released": True}, request_id=_rid(request)))

    ser = DevicePatchSerializer(data=request.data, partial=True)
    ser.is_valid(raise_exception=True)
    data = ser.validated_data
    before = {"label": device.label, "status": device.status, "branch": str(device.branch_id or "")}
    if "branch_id" in data:
        branch, err = _get_branch(request, data["branch_id"])
        if err:
            return err
        device.branch = branch
    if "label" in data:
        device.label = data["label"].strip()
    if "status" in data:
        device.status = data["status"]
    device.save(update_fields=["branch", "label", "status", "updated_at"])
    after = {"label": device.label, "status": device.status, "branch": str(device.branch_id or "")}
    audit_request(
        request,
        action="biometric.device_update",
        object_type="AttendanceDevice",
        object_id=device.id,
        before=before,
        after=after,
        only_if_changed=True,
    )
    return Response(envelope(data=DeviceRowSerializer(_get_device(request, device.id)).data, request_id=_rid(request)))


@api_view(["GET", "POST"])
@permission_classes(PERMS)
def device_commands(request, device_id):
    device = _get_device(request, device_id)
    if device is None:
        return _error(request, "not_found", "Device not found", status.HTTP_404_NOT_FOUND)

    if request.method == "GET":
        rows = DeviceCommand.objects.filter(device=device).order_by("-id")[:50]
        return Response(envelope(data=CommandSerializer(rows, many=True).data, request_id=_rid(request)))

    ser = CommandCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    kind = ser.validated_data["kind"]
    if kind == "push_staff":
        queued = queue_push_staff(device, actor=request.user)
    elif kind == "fetch_logs":
        queue_command(
            device,
            DeviceCommand.Kind.FETCH_LOGS,
            {
                "start": f"{ser.validated_data['from'].isoformat()} 00:00:00",
                "end": f"{ser.validated_data['to'].isoformat()} 23:59:59",
            },
            actor=request.user,
        )
        queued = 1
    else:
        queue_command(device, kind, actor=request.user)
        queued = 1
    audit_request(
        request,
        action="biometric.device_command",
        object_type="AttendanceDevice",
        object_id=device.id,
        payload={"kind": kind, "queued": queued},
    )
    return Response(envelope(data={"queued": queued}, request_id=_rid(request)), status=status.HTTP_201_CREATED)


@api_view(["GET"])
@permission_classes(PERMS)
def device_users(request, device_id):
    device = _get_device(request, device_id)
    if device is None:
        return _error(request, "not_found", "Device not found", status.HTTP_404_NOT_FOUND)
    rows = device.device_users.all()
    return Response(envelope(data=DeviceUserSerializer(rows, many=True).data, request_id=_rid(request)))


@api_view(["GET", "PATCH"])
@permission_classes(PERMS)
def attendance_settings(request):
    obj = get_attendance_settings(request.tenant)
    if request.method == "GET":
        return Response(envelope(data=AttendanceSettingsSerializer(obj).data, request_id=_rid(request)))
    before = AttendanceSettingsSerializer(obj).data
    ser = AttendanceSettingsSerializer(obj, data=request.data, partial=True)
    ser.is_valid(raise_exception=True)
    ser.save()
    audit_request(
        request,
        action="biometric.settings_update",
        object_type="AttendanceSettings",
        object_id=obj.pk,
        before={k: str(v) for k, v in before.items()},
        after={k: str(v) for k, v in ser.data.items()},
        only_if_changed=True,
    )
    return Response(envelope(data=ser.data, request_id=_rid(request)))


_DATETIME = serializers.DateTimeField()


def _hhmm(value) -> str | None:
    return value.strftime("%H:%M") if value is not None else None


def _staff_row(user: User, consent=None, hours: StaffWorkHours | None = None) -> dict:
    consent_at = active_consent_at(consent)
    return {
        "id": str(user.id),
        "username": user.login_name,
        "role": user.role,
        "is_active": user.is_active,
        "device_user_id": user.biometric_ref,
        "consent_at": _DATETIME.to_representation(consent_at) if consent_at else None,
        # own shift times (biometric.md § Work hours); null = the shop's default applies
        "work_start": _hhmm(hours.work_start) if hours else None,
        "work_end": _hhmm(hours.work_end) if hours else None,
    }


def _own_hours(tenant, user: User) -> StaffWorkHours | None:
    return StaffWorkHours.objects.for_tenant(tenant).filter(user=user).first()


@api_view(["GET"])
@permission_classes(PERMS)
def staff(request):
    rows = User.objects.filter(tenant=request.tenant).order_by("login_name")
    consents = consents_by_user(request.tenant)
    hours = work_hours_by_user(request.tenant)
    return Response(
        envelope(
            data=[_staff_row(u, consents.get(u.id), hours.get(u.id)) for u in rows], request_id=_rid(request)
        )
    )


@api_view(["PUT"])
@permission_classes(PERMS)
def staff_hours(request, user_id):
    """Own shift times ``{work_start, work_end}`` ("HH:MM" or both null = shop default)."""
    user = User.objects.filter(tenant=request.tenant, pk=user_id).first()
    if user is None:
        return _error(request, "not_found", "Staff member not found", status.HTTP_404_NOT_FOUND)
    ser = StaffHoursSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    old = _own_hours(request.tenant, user)
    before = {"work_start": _hhmm(old.work_start) if old else "", "work_end": _hhmm(old.work_end) if old else ""}
    row = set_staff_work_hours(
        tenant=request.tenant,
        user=user,
        work_start=ser.validated_data["work_start"],
        work_end=ser.validated_data["work_end"],
    )
    after = {"work_start": _hhmm(row.work_start) if row else "", "work_end": _hhmm(row.work_end) if row else ""}
    audit_request(
        request,
        action="biometric.staff_hours",
        object_type="User",
        object_id=user.id,
        before=before,
        after=after,
        only_if_changed=True,
    )
    consent = consents_by_user(request.tenant).get(user.id)
    return Response(envelope(data={"staff": _staff_row(user, consent, row)}, request_id=_rid(request)))


@api_view(["PUT"])
@permission_classes(PERMS)
def staff_detail(request, user_id):
    user = User.objects.filter(tenant=request.tenant, pk=user_id).first()
    if user is None:
        return _error(request, "not_found", "Staff member not found", status.HTTP_404_NOT_FOUND)
    ser = StaffDeviceIdSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    before = user.biometric_ref
    try:
        result = update_staff_biometric(
            tenant=request.tenant,
            user=user,
            device_user_id=ser.validated_data["device_user_id"],
            consent=ser.validated_data.get("consent"),
            actor=request.user,
        )
    except DeviceIdTaken as exc:
        return _error(request, "device_id_taken", str(exc), status.HTTP_409_CONFLICT)
    except ConsentRequired as exc:
        return _error(request, "consent_required", str(exc), status.HTTP_400_BAD_REQUEST)
    except ValueError as exc:
        return _error(request, "validation_error", str(exc), status.HTTP_400_BAD_REQUEST)
    audit_request(
        request,
        action="biometric.staff_device_id",
        object_type="User",
        object_id=user.id,
        before={"device_user_id": before},
        after={"device_user_id": user.biometric_ref},
        only_if_changed=True,
    )
    if result.consent_change:
        audit_request(
            request,
            action="biometric.staff_consent",
            object_type="User",
            object_id=user.id,
            payload={"consent": result.consent_change, "device_user_id": user.biometric_ref},
        )
    return Response(
        envelope(
            data={
                "staff": _staff_row(user, result.consent, _own_hours(request.tenant, user)),
                "replayed": result.replayed,
            },
            request_id=_rid(request),
        )
    )


@api_view(["GET"])
@permission_classes(PERMS)
def events(request):
    tenant = request.tenant
    params = request.query_params
    qs = AttendanceEvent.objects.for_tenant(tenant).select_related("device", "user")
    status_filter = (params.get("status") or "").strip()
    if status_filter:
        if status_filter not in AttendanceEvent.Status.values:
            return _error(request, "validation_error", "Unknown status", status.HTTP_400_BAD_REQUEST)
        qs = qs.filter(status=status_filter)
    try:
        if params.get("device"):
            qs = qs.filter(device_id=params["device"])
        if params.get("user"):
            qs = qs.filter(user_id=params["user"])
        date_from = date.fromisoformat(params["from"]) if params.get("from") else None
        date_to = date.fromisoformat(params["to"]) if params.get("to") else None
    except (ValueError, DjangoValidationError) as exc:  # bad UUID / date
        return _error(request, "validation_error", f"Bad filter: {exc}", status.HTTP_400_BAD_REQUEST)
    if date_from and date_to and (date_to - date_from).days > 31:
        return _error(request, "validation_error", "Date range max 31 days", status.HTTP_400_BAD_REQUEST)
    tz = shop_tz(tenant)
    if date_from:
        qs = qs.filter(punch_at__gte=datetime.combine(date_from, time.min, tzinfo=tz))
    if date_to:
        qs = qs.filter(punch_at__lt=datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=tz))
    try:
        rows, meta = paginate(qs.order_by("-punch_at"), params, cap=200)
    except PaginationError as exc:
        return _error(request, "validation_error", str(exc), status.HTTP_400_BAD_REQUEST)
    return Response(
        envelope(data=AttendanceEventSerializer(rows, many=True).data, request_id=_rid(request), meta=meta)
    )
