"""Shop API shapes — docs/v2/types/biometric.md § Shop API."""
from __future__ import annotations

from rest_framework import serializers

from apps.biometric.models import (
    AttendanceDevice,
    AttendanceEvent,
    AttendanceSettings,
    DeviceCommand,
    DeviceUser,
)
from apps.biometric.services import is_online

SHOP_COMMANDS = ("check", "reboot", "query_users", "push_staff", "fetch_logs")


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


class AttendanceSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = AttendanceSettings
        fields = ("double_tap_seconds", "max_shift_hours")


class StaffDeviceIdSerializer(serializers.Serializer):
    device_user_id = serializers.CharField(max_length=32, allow_blank=True)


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
