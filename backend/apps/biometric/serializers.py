"""Shop API shapes — docs/v2/types/biometric.md § Shop API."""
from __future__ import annotations

from rest_framework import serializers

from apps.biometric.config import effective_settings
from apps.biometric.drivers import DRIVERS, get_driver
from apps.biometric.models import (
    AttendanceDevice,
    AttendanceEvent,
    AttendanceSettings,
    DeviceCommand,
    DeviceProfile,
    DeviceRequestLog,
    DeviceUser,
)
from apps.biometric.services import FEATURE_KEY, is_online

SHOP_COMMANDS = ("check", "reboot", "query_users", "push_staff", "fetch_logs")
OPS_COMMANDS = ("check", "info", "reboot", "query_users")


class DeviceRowSerializer(serializers.ModelSerializer):
    branch = serializers.SerializerMethodField()
    profile = serializers.SerializerMethodField()
    online = serializers.SerializerMethodField()
    pending_commands = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = AttendanceDevice
        fields = (
            "id",
            "serial_number",
            "label",
            "status",
            "branch",
            "profile",
            "online",
            "last_seen_at",
            "last_ip",
            "last_punch_at",
            "claimed_at",
            "info",
            "pending_commands",
        )
        read_only_fields = fields

    def get_branch(self, obj):
        b = obj.branch
        return {"id": str(b.id), "code": b.code, "name": b.name} if b else None

    def get_profile(self, obj):
        return {"code": obj.profile.code, "name": obj.profile.name}

    def get_online(self, obj) -> bool:
        return is_online(obj)


class DeviceCreateSerializer(serializers.Serializer):
    serial_number = serializers.CharField(max_length=64)
    label = serializers.CharField(max_length=128, required=False, allow_blank=True, default="")
    branch_id = serializers.UUIDField(required=False, allow_null=True, default=None)


class DevicePatchSerializer(serializers.Serializer):
    label = serializers.CharField(max_length=128, required=False, allow_blank=True)
    branch_id = serializers.UUIDField(required=False, allow_null=True)
    status = serializers.ChoiceField(
        choices=[AttendanceDevice.Status.ACTIVE, AttendanceDevice.Status.DISABLED], required=False
    )


class CommandCreateSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=SHOP_COMMANDS)
    to = serializers.DateField(required=False)  # fetch_logs only, shop-local dates (with ``from``)

    def get_fields(self):
        fields = super().get_fields()
        fields["from"] = serializers.DateField(required=False)  # a Python keyword, so added here
        return fields

    def validate(self, attrs):
        if attrs["kind"] == "fetch_logs":
            start, end = attrs.get("from"), attrs.get("to")
            if not start or not end:
                raise serializers.ValidationError("fetch_logs needs from and to dates")
            if end < start:
                raise serializers.ValidationError("to must be on or after from")
            if (end - start).days > 31:
                raise serializers.ValidationError("Date range max 31 days")
        return attrs


class CommandSerializer(serializers.ModelSerializer):
    class Meta:
        model = DeviceCommand
        fields = ("id", "kind", "payload", "status", "attempts", "sent_at", "done_at", "return_code", "created_at")
        read_only_fields = fields


class DeviceUserSerializer(serializers.ModelSerializer):
    class Meta:
        model = DeviceUser
        fields = ("device_user_id", "name", "last_seen_at")
        read_only_fields = fields


def _hhmm_field(**kw) -> serializers.TimeField:
    """Shop-local ``"HH:MM"`` (24 h) in and out — biometric.md § Work hours."""
    return serializers.TimeField(format="%H:%M", input_formats=["%H:%M"], allow_null=True, **kw)


def check_work_hours(start, end, *, errors_key: str = "work_end") -> None:
    """Both or neither, and not equal (end before start = ends the next day)."""
    if (start is None) != (end is None):
        raise serializers.ValidationError(
            {"work_start" if start is None else "work_end": ["Set both shift start and end, or neither"]}
        )
    if start is not None and start == end:
        raise serializers.ValidationError({errors_key: ["Shift end must differ from shift start"]})


class AttendanceSettingsSerializer(serializers.ModelSerializer):
    work_start = _hhmm_field(required=False)
    work_end = _hhmm_field(required=False)
    half_day_minutes = serializers.IntegerField(min_value=60, max_value=720, allow_null=True, required=False)
    late_grace_minutes = serializers.IntegerField(min_value=0, max_value=120, required=False)

    class Meta:
        model = AttendanceSettings
        fields = (
            "double_tap_seconds",
            "max_shift_hours",
            "work_start",
            "work_end",
            "late_grace_minutes",
            "half_day_minutes",
        )

    def validate(self, attrs):
        inst = self.instance
        start = attrs["work_start"] if "work_start" in attrs else getattr(inst, "work_start", None)
        end = attrs["work_end"] if "work_end" in attrs else getattr(inst, "work_end", None)
        check_work_hours(start, end)  # on the result of the PATCH
        return attrs


class StaffHoursSerializer(serializers.Serializer):
    """``PUT staff/<id>/hours/``: both keys required; both null = back to the shop default."""

    work_start = _hhmm_field()
    work_end = _hhmm_field()

    def validate(self, attrs):
        check_work_hours(attrs["work_start"], attrs["work_end"])
        return attrs


class _OptionalBoolean(serializers.BooleanField):
    # DRF reads a missing checkbox in form data as False; here missing must mean "not sent".
    default_empty_html = serializers.empty


class StaffDeviceIdSerializer(serializers.Serializer):
    device_user_id = serializers.CharField(max_length=32, allow_blank=True)
    consent = _OptionalBoolean(required=False)  # biometric.md § Staff consent


class AttendanceEventSerializer(serializers.ModelSerializer):
    device_label = serializers.SerializerMethodField()
    user = serializers.SerializerMethodField()

    class Meta:
        model = AttendanceEvent
        fields = (
            "id",
            "device_serial",
            "device_label",
            "device_user_id",
            "punch_at",
            "status",
            "action",
            "detail",
            "user",
            "shift",
            "status_code",
            "verify_code",
        )
        read_only_fields = fields

    def get_device_label(self, obj) -> str:
        return obj.device.label if obj.device else ""

    def get_user(self, obj):
        u = obj.user
        return {"id": str(u.id), "username": u.login_name} if u else None


# ---------------------------------------------------------------------------
# Ops / superadmin shapes — biometric.md § Ops / superadmin API
# ---------------------------------------------------------------------------


class OpsDeviceRowSerializer(DeviceRowSerializer):
    """``OpsDeviceRow``. Context ``feature_plan_ids``: plans with ``hr.biometric`` on (one query
    for the whole list instead of one per shop)."""

    tenant = serializers.SerializerMethodField()
    punches_7d = serializers.IntegerField(read_only=True, default=0)

    class Meta(DeviceRowSerializer.Meta):
        fields = DeviceRowSerializer.Meta.fields + ("tenant", "overrides", "apply_from", "created_at", "punches_7d")
        read_only_fields = fields

    def get_tenant(self, obj):
        t = obj.tenant
        if t is None:
            return None
        plan_ids = self.context.get("feature_plan_ids")
        feature_on = (t.plan_id in plan_ids) if plan_ids is not None else t.has_feature(FEATURE_KEY)
        return {"id": str(t.id), "slug": t.slug, "name": t.name, "feature_on": bool(feature_on)}


class OpsDeviceDetailSerializer(OpsDeviceRowSerializer):
    effective_settings = serializers.SerializerMethodField()
    device_users = serializers.SerializerMethodField()

    class Meta(OpsDeviceRowSerializer.Meta):
        fields = OpsDeviceRowSerializer.Meta.fields + ("effective_settings", "device_users", "att_stamp", "op_stamp")
        read_only_fields = fields

    def get_effective_settings(self, obj) -> dict:
        return effective_settings(obj)

    def get_device_users(self, obj) -> int:
        return obj.device_users.count()


class OpsDevicePatchSerializer(serializers.Serializer):
    tenant_id = serializers.UUIDField(required=False, allow_null=True)
    branch_id = serializers.UUIDField(required=False, allow_null=True)
    profile_code = serializers.CharField(max_length=64, required=False)
    overrides = serializers.JSONField(required=False)
    label = serializers.CharField(max_length=128, required=False, allow_blank=True)
    status = serializers.ChoiceField(
        choices=[AttendanceDevice.Status.ACTIVE, AttendanceDevice.Status.DISABLED], required=False
    )


class OpsCommandCreateSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=OPS_COMMANDS)


class DeviceRequestLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = DeviceRequestLog
        fields = (
            "id",
            "created_at",
            "serial",
            "method",
            "path",
            "query",
            "body",
            "response_status",
            "response_body",
            "ip",
        )
        read_only_fields = fields


class OpsProfileSerializer(serializers.ModelSerializer):
    """``OpsProfile`` (``device_count`` comes from an annotation)."""

    driver_label = serializers.CharField(source="get_driver_display", read_only=True)
    defaults = serializers.SerializerMethodField()
    device_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = DeviceProfile
        fields = (
            "id",
            "code",
            "name",
            "driver",
            "driver_label",
            "settings",
            "is_default",
            "notes",
            "defaults",
            "device_count",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_defaults(self, obj) -> dict:
        try:
            return get_driver(obj.driver).DEFAULTS
        except ValueError:  # a profile row for a driver this build doesn't have
            return {}


def _settings_errors(driver: str, value) -> None:
    errors = get_driver(driver).validate_settings(value)
    if errors:
        raise serializers.ValidationError({"settings": errors})


class OpsProfileCreateSerializer(serializers.Serializer):
    code = serializers.SlugField(max_length=64)
    name = serializers.CharField(max_length=128)
    driver = serializers.ChoiceField(choices=[c for c in DeviceProfile.Driver.values if c in DRIVERS])
    settings = serializers.JSONField(required=False, default=dict)
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    is_default = serializers.BooleanField(required=False, default=False)

    def validate_code(self, value: str) -> str:
        if DeviceProfile.objects.filter(code=value).exists():
            raise serializers.ValidationError("A profile with this code already exists")
        return value

    def validate(self, attrs):
        _settings_errors(attrs["driver"], attrs.get("settings", {}))
        return attrs


class OpsProfilePatchSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=128, required=False)
    settings = serializers.JSONField(required=False)
    notes = serializers.CharField(required=False, allow_blank=True)
    is_default = serializers.BooleanField(required=False)
    # Sent back unchanged by a form is fine; a different value is refused.
    code = serializers.CharField(required=False)
    driver = serializers.CharField(required=False)

    def validate(self, attrs):
        profile: DeviceProfile = self.context["profile"]
        errors = {}
        for field in ("code", "driver"):
            if field in attrs and attrs[field] != getattr(profile, field):
                errors[field] = [f"{field} can't be changed — create a new profile instead"]
        if attrs.get("is_default") is False and profile.is_default:
            errors["is_default"] = ["Make another profile the default instead"]
        if errors:
            raise serializers.ValidationError(errors)
        if "settings" in attrs:
            _settings_errors(profile.driver, attrs["settings"])
        return attrs
