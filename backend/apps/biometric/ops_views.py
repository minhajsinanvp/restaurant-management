"""Superadmin biometric API ``/api/v1/ops/biometric/`` — biometric.md § Ops / superadmin API.

Platform superuser only. Devices of every shop (pending ones first), profiles (the global
settings layer) and the device request log. Every write is audited as ``ops.biometric.*`` with
tenant = the device's shop when it has one.
"""
from __future__ import annotations

import json
from datetime import timedelta

from django.db import transaction
from django.db.models import Case, Count, IntegerField, OuterRef, Q, Subquery, Value, When
from django.db.models.deletion import ProtectedError
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.audit.services import record_audit
from apps.biometric.drivers import validate_settings
from apps.biometric.models import (
    AttendanceDevice,
    AttendanceEvent,
    DeviceCommand,
    DeviceProfile,
    DeviceRequestLog,
)
from apps.biometric.serializers import (
    CommandSerializer,
    DeviceRequestLogSerializer,
    OpsCommandCreateSerializer,
    OpsDeviceDetailSerializer,
    OpsDevicePatchSerializer,
    OpsDeviceRowSerializer,
    OpsProfileCreateSerializer,
    OpsProfilePatchSerializer,
    OpsProfileSerializer,
)
from apps.biometric.services import (
    FEATURE_KEY,
    SerialTaken,
    claim_device,
    queue_command,
    release_device,
)
from apps.core.exceptions import envelope, error_envelope
from apps.core.models import Branch, PlanFeature, Tenant
from apps.core.permissions import IsPlatformSuperuser
from apps.core.services import PLATFORM_SLUGS

PERMS = [IsPlatformSuperuser]
MAX_DEVICES = 500
LOG_LIMIT_DEFAULT = 100
LOG_LIMIT_MAX = 300
PENDING_COMMAND_STATES = [DeviceCommand.Status.QUEUED, DeviceCommand.Status.SENT]
Status = AttendanceDevice.Status


def _rid(request) -> str:
    return getattr(request, "request_id", None) or ""


def _error(request, code: str, message: str, http: int, details: dict | None = None) -> Response:
    return Response(
        error_envelope(code=code, message=message, details=details, request_id=_rid(request)), status=http
    )


def _invalid(request, field: str, message: str) -> Response:
    return _error(request, "validation_error", message, status.HTTP_400_BAD_REQUEST, {field: [message]})


def _audit(request, action: str, *, tenant: Tenant | None, object_type: str, object_id, payload: dict) -> None:
    record_audit(
        action=action,
        tenant=tenant,
        actor=request.user,
        object_type=object_type,
        object_id=str(object_id),
        request_id=_rid(request),
        payload=payload,
    )


def _changes(before: dict, after: dict) -> dict:
    changed = [k for k in after if before.get(k) != after.get(k)]
    return {
        "changed": changed,
        "before": {k: before.get(k, "") for k in changed},
        "after": {k: after[k] for k in changed},
    }


def _feature_plan_ids() -> set:
    return set(
        PlanFeature.objects.filter(feature_key=FEATURE_KEY, enabled=True).values_list("plan_id", flat=True)
    )


def _count_per_device(qs) -> Coalesce:
    """Correlated COUNT (two Count() joins on one query would multiply each other)."""
    sub = qs.filter(device=OuterRef("pk")).order_by().values("device").annotate(n=Count("pk")).values("n")
    return Coalesce(Subquery(sub, output_field=IntegerField()), Value(0))


def _devices_qs():
    since = timezone.now() - timedelta(days=7)
    return AttendanceDevice.objects.select_related("tenant", "branch", "profile").annotate(
        pending_commands=_count_per_device(DeviceCommand.objects.filter(status__in=PENDING_COMMAND_STATES)),
        punches_7d=_count_per_device(AttendanceEvent.objects.filter(punch_at__gte=since)),
    )


def _detail(request, device_id, http: int = status.HTTP_200_OK) -> Response:
    device = _devices_qs().get(pk=device_id)
    data = OpsDeviceDetailSerializer(device, context={"feature_plan_ids": _feature_plan_ids()}).data
    return Response(envelope(data=data, request_id=_rid(request)), status=http)


def _device_snapshot(device: AttendanceDevice) -> dict:
    return {
        "tenant": device.tenant.slug if device.tenant_id else "",
        "branch": str(device.branch_id or ""),
        "profile": device.profile.code,
        "overrides": json.dumps(device.overrides, sort_keys=True),
        "label": device.label,
        "status": device.status,
    }


# ---------------------------------------------------------------------------
# Devices
# ---------------------------------------------------------------------------


@api_view(["GET"])
@permission_classes(PERMS)
def devices(request):
    params = request.query_params
    qs = _devices_qs()
    wanted = (params.get("status") or "").strip()
    if wanted:
        if wanted not in Status.values:
            return _invalid(request, "status", "status must be pending, active or disabled")
        qs = qs.filter(status=wanted)
    q = (params.get("q") or "").strip()
    if q:
        qs = qs.filter(Q(serial_number__icontains=q) | Q(label__icontains=q) | Q(tenant__slug__icontains=q))
    qs = qs.annotate(
        pending_first=Case(When(status=Status.PENDING, then=Value(0)), default=Value(1), output_field=IntegerField())
    ).order_by("pending_first", "tenant__slug", "serial_number")[:MAX_DEVICES]
    data = OpsDeviceRowSerializer(qs, many=True, context={"feature_plan_ids": _feature_plan_ids()}).data
    return Response(envelope(data=data, request_id=_rid(request)))


@api_view(["GET", "PATCH", "DELETE"])
@permission_classes(PERMS)
def device_detail(request, device_id):
    if not AttendanceDevice.objects.filter(pk=device_id).exists():
        return _error(request, "not_found", "Device not found", status.HTTP_404_NOT_FOUND)
    if request.method == "GET":
        return _detail(request, device_id)
    if request.method == "DELETE":
        return _delete_device(request, device_id)
    return _patch_device(request, device_id)


def _delete_device(request, device_id) -> Response:
    """Only a pending device with no shop (junk / test serial). It comes back as pending if it
    connects again."""
    with transaction.atomic():
        device = AttendanceDevice.objects.select_for_update().filter(pk=device_id).first()
        if device is None:
            return _error(request, "not_found", "Device not found", status.HTTP_404_NOT_FOUND)
        if device.tenant_id is not None or device.status != Status.PENDING:
            return _error(
                request,
                "device_in_use",
                "This device belongs to a shop. Release it first; its punches stay with the shop.",
                status.HTTP_409_CONFLICT,
            )
        serial = device.serial_number
        device.delete()
    _audit(
        request,
        "ops.biometric.device_delete",
        tenant=None,
        object_type="AttendanceDevice",
        object_id=device_id,
        payload={"serial_number": serial},
    )
    return Response(envelope(data={"id": str(device_id), "deleted": True}, request_id=_rid(request)))


def _patch_device(request, device_id) -> Response:
    """All rules checked before anything is written; one transaction, so a refused field
    changes nothing (biometric.md § Ops API, Device PATCH rules)."""
    ser = OpsDevicePatchSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    data = ser.validated_data

    with transaction.atomic():
        # No select_related here: FOR UPDATE can't lock the nullable side of an outer join.
        device = AttendanceDevice.objects.select_for_update().filter(pk=device_id).first()
        if device is None:
            return _error(request, "not_found", "Device not found", status.HTTP_404_NOT_FOUND)
        before = _device_snapshot(device)
        old_tenant = device.tenant

        # 1) shop: claim / release / no-op / refuse
        move = None  # "claim" | "release"
        target = old_tenant
        if "tenant_id" in data:
            if data["tenant_id"] is None:
                if old_tenant is not None:
                    move, target = "release", None
            else:
                shop = Tenant.objects.exclude(slug__in=PLATFORM_SLUGS).filter(pk=data["tenant_id"]).first()
                if shop is None:
                    return _error(request, "not_found", "Shop not found", status.HTTP_404_NOT_FOUND)
                if old_tenant is None:
                    move, target = "claim", shop
                elif old_tenant.id != shop.id:
                    return _error(
                        request,
                        "release_first",
                        f"This device is in shop {old_tenant.slug}. Release it first "
                        "(its punches stay with that shop), then assign it.",
                        status.HTTP_409_CONFLICT,
                    )

        # 2) branch of the (new) shop
        branch = device.branch
        if "branch_id" in data:
            if target is None:
                return _invalid(request, "branch_id", "Assign the device to a shop first")
            if data["branch_id"] is None:
                branch = None
            else:
                branch = Branch.objects.filter(tenant=target, pk=data["branch_id"], is_active=True).first()
                if branch is None:
                    return _invalid(request, "branch_id", "Not an active branch of this shop")
        elif move == "claim":
            branch = None

        # 3) profile (same driver only) and overrides
        profile = device.profile
        if "profile_code" in data:
            profile = DeviceProfile.objects.filter(code=data["profile_code"].strip()).first()
            if profile is None:
                return _invalid(request, "profile_code", "Unknown profile")
            if profile.driver != device.profile.driver:
                return _invalid(request, "profile_code", "That profile is for another kind of device")
        if "overrides" in data:
            errors = validate_settings(profile.driver, data["overrides"])
            if errors:
                return _error(
                    request, "validation_error", errors[0], status.HTTP_400_BAD_REQUEST, {"overrides": errors}
                )

        # 4) status needs a shop (pending is set by releasing)
        if "status" in data and target is None:
            return _invalid(request, "status", "Only a device in a shop can be active or disabled")

        # --- apply ---
        if move == "release":
            release_device(device)
        elif move == "claim":
            try:
                device = claim_device(
                    tenant=target,
                    serial=device.serial_number,
                    label=data.get("label", device.label),
                    branch=branch,
                    actor=request.user,
                )
            except SerialTaken as exc:  # can't happen under the row lock; kept for safety
                return _error(request, "release_first", str(exc), status.HTTP_409_CONFLICT)
            except ValueError as exc:
                return _invalid(request, "tenant_id", str(exc))
        device.branch = branch if target is not None else None
        device.profile = profile
        if "overrides" in data:
            device.overrides = data["overrides"]
        if "label" in data:
            device.label = data["label"].strip()
        if "status" in data:
            device.status = data["status"]
        device.save()
        after = _device_snapshot(device)

    if move == "release":
        _audit(
            request,
            "ops.biometric.device_release",
            tenant=old_tenant,
            object_type="AttendanceDevice",
            object_id=device.id,
            payload={"serial_number": device.serial_number},
        )
    elif move == "claim":
        _audit(
            request,
            "ops.biometric.device_claim",
            tenant=target,
            object_type="AttendanceDevice",
            object_id=device.id,
            payload={"serial_number": device.serial_number, "label": device.label},
        )
    diff = _changes(before, after)
    if diff["changed"]:
        _audit(
            request,
            "ops.biometric.device_update",
            tenant=target or old_tenant,
            object_type="AttendanceDevice",
            object_id=device.id,
            payload={"serial_number": device.serial_number, **diff},
        )
    return _detail(request, device.id)


@api_view(["GET"])
@permission_classes(PERMS)
def device_log(request, device_id):
    device = AttendanceDevice.objects.filter(pk=device_id).first()
    if device is None:
        return _error(request, "not_found", "Device not found", status.HTTP_404_NOT_FOUND)
    raw = (request.query_params.get("limit") or "").strip()
    try:
        limit = int(raw) if raw else LOG_LIMIT_DEFAULT
    except ValueError:
        return _invalid(request, "limit", "limit must be a whole number")
    if limit < 1:
        return _invalid(request, "limit", "limit must be at least 1")
    rows = DeviceRequestLog.objects.filter(device=device).order_by("-id")[: min(limit, LOG_LIMIT_MAX)]
    return Response(envelope(data=DeviceRequestLogSerializer(rows, many=True).data, request_id=_rid(request)))


@api_view(["GET", "POST"])
@permission_classes(PERMS)
def device_commands(request, device_id):
    device = AttendanceDevice.objects.select_related("tenant").filter(pk=device_id).first()
    if device is None:
        return _error(request, "not_found", "Device not found", status.HTTP_404_NOT_FOUND)
    if request.method == "GET":
        rows = DeviceCommand.objects.filter(device=device).order_by("-id")[:50]
        return Response(envelope(data=CommandSerializer(rows, many=True).data, request_id=_rid(request)))

    ser = OpsCommandCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    if device.tenant_id is None or device.status != Status.ACTIVE:
        return _invalid(request, "kind", "Commands go only to an active device in a shop")
    kind = ser.validated_data["kind"]
    queue_command(device, kind, actor=request.user)
    _audit(
        request,
        "ops.biometric.device_command",
        tenant=device.tenant,
        object_type="AttendanceDevice",
        object_id=device.id,
        payload={"serial_number": device.serial_number, "kind": kind, "queued": 1},
    )
    return Response(envelope(data={"queued": 1}, request_id=_rid(request)), status=status.HTTP_201_CREATED)


# ---------------------------------------------------------------------------
# Profiles (global settings layer)
# ---------------------------------------------------------------------------


def _profiles_qs():
    return DeviceProfile.objects.annotate(device_count=Count("devices")).order_by("driver", "code")


def _profile_data(request, profile_id, http: int = status.HTTP_200_OK) -> Response:
    data = OpsProfileSerializer(_profiles_qs().get(pk=profile_id)).data
    return Response(envelope(data=data, request_id=_rid(request)), status=http)


def _profile_snapshot(profile: DeviceProfile) -> dict:
    return {
        "name": profile.name,
        "settings": json.dumps(profile.settings, sort_keys=True),
        "notes": profile.notes,
        "is_default": str(profile.is_default),
    }


def _make_default(profile: DeviceProfile) -> None:
    """One default per driver (DB constraint): clear the old one first, same transaction."""
    DeviceProfile.objects.select_for_update().filter(driver=profile.driver, is_default=True).exclude(
        pk=profile.pk
    ).update(is_default=False)


@api_view(["GET", "POST"])
@permission_classes(PERMS)
def profiles(request):
    if request.method == "GET":
        data = OpsProfileSerializer(_profiles_qs(), many=True).data
        return Response(envelope(data=data, request_id=_rid(request)))

    ser = OpsProfileCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    v = ser.validated_data
    with transaction.atomic():
        profile = DeviceProfile(
            code=v["code"],
            name=v["name"].strip(),
            driver=v["driver"],
            settings=v.get("settings") or {},
            notes=v.get("notes") or "",
            is_default=bool(v.get("is_default")),
        )
        if profile.is_default:
            _make_default(profile)
        profile.save()
    _audit(
        request,
        "ops.biometric.profile_create",
        tenant=None,
        object_type="DeviceProfile",
        object_id=profile.id,
        payload={"code": profile.code, "driver": profile.driver, **_profile_snapshot(profile)},
    )
    return _profile_data(request, profile.id, status.HTTP_201_CREATED)


@api_view(["PATCH", "DELETE"])
@permission_classes(PERMS)
def profile_detail(request, profile_id):
    profile = DeviceProfile.objects.filter(pk=profile_id).first()
    if profile is None:
        return _error(request, "not_found", "Profile not found", status.HTTP_404_NOT_FOUND)

    if request.method == "DELETE":
        if profile.is_default or profile.devices.exists():
            return _error(
                request,
                "profile_in_use",
                "Only a profile that no device uses and that is not the default can be deleted.",
                status.HTTP_409_CONFLICT,
            )
        snapshot = {"code": profile.code, "driver": profile.driver, **_profile_snapshot(profile)}
        try:
            profile.delete()
        except ProtectedError:  # a device took it meanwhile
            return _error(request, "profile_in_use", "A device uses this profile.", status.HTTP_409_CONFLICT)
        _audit(
            request,
            "ops.biometric.profile_delete",
            tenant=None,
            object_type="DeviceProfile",
            object_id=profile_id,
            payload=snapshot,
        )
        return Response(envelope(data={"id": str(profile_id), "deleted": True}, request_id=_rid(request)))

    ser = OpsProfilePatchSerializer(data=request.data, context={"profile": profile})
    ser.is_valid(raise_exception=True)
    v = ser.validated_data
    with transaction.atomic():
        profile = DeviceProfile.objects.select_for_update().get(pk=profile_id)
        before = _profile_snapshot(profile)
        if "name" in v:
            profile.name = v["name"].strip()
        if "settings" in v:
            profile.settings = v["settings"]
        if "notes" in v:
            profile.notes = v["notes"]
        if v.get("is_default") and not profile.is_default:
            _make_default(profile)
            profile.is_default = True
        profile.save()
        after = _profile_snapshot(profile)
    diff = _changes(before, after)
    if diff["changed"]:
        _audit(
            request,
            "ops.biometric.profile_update",
            tenant=None,
            object_type="DeviceProfile",
            object_id=profile.id,
            payload={"code": profile.code, **diff},
        )
    return _profile_data(request, profile.id)
