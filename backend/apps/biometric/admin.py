"""Django admin = superadmin screen for profiles / devices until the ops UI ships (biometric.md)."""
from django.contrib import admin

from apps.biometric.models import (
    AttendanceDevice,
    AttendanceEvent,
    AttendanceSettings,
    DeviceCommand,
    DeviceProfile,
    DeviceRequestLog,
    DeviceUser,
)


@admin.register(DeviceProfile)
class DeviceProfileAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "driver", "is_default", "updated_at")
    list_filter = ("driver", "is_default")


@admin.register(AttendanceDevice)
class AttendanceDeviceAdmin(admin.ModelAdmin):
    list_display = ("serial_number", "tenant", "branch", "label", "status", "profile", "last_seen_at", "last_ip")
    list_filter = ("status", "profile")
    search_fields = ("serial_number", "label", "tenant__slug")
    readonly_fields = ("last_seen_at", "last_ip", "info", "att_stamp", "op_stamp", "last_punch_at", "created_at", "updated_at")


@admin.register(AttendanceSettings)
class AttendanceSettingsAdmin(admin.ModelAdmin):
    list_display = ("tenant", "double_tap_seconds", "max_shift_hours", "updated_at")


@admin.register(DeviceUser)
class DeviceUserAdmin(admin.ModelAdmin):
    list_display = ("device", "device_user_id", "name", "last_seen_at")
    search_fields = ("device__serial_number", "device_user_id", "name")


@admin.register(AttendanceEvent)
class AttendanceEventAdmin(admin.ModelAdmin):
    list_display = ("punch_at", "tenant", "device_serial", "device_user_id", "user", "status", "action")
    list_filter = ("status", "action")
    search_fields = ("device_serial", "device_user_id", "tenant__slug")
    readonly_fields = [f.name for f in AttendanceEvent._meta.fields]


@admin.register(DeviceCommand)
class DeviceCommandAdmin(admin.ModelAdmin):
    list_display = ("id", "device", "kind", "status", "attempts", "sent_at", "done_at", "return_code")
    list_filter = ("kind", "status")
    readonly_fields = ("wire", "sent_at", "done_at", "return_code", "attempts", "created_at")


@admin.register(DeviceRequestLog)
class DeviceRequestLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "serial", "method", "path", "response_status", "ip")
    list_filter = ("method", "response_status")
    search_fields = ("serial",)
    readonly_fields = [f.name for f in DeviceRequestLog._meta.fields]
