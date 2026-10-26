"""Django admin — fallback superadmin screen next to /superadmin/biometric (biometric.md § Ops)."""
from django import forms
from django.contrib import admin

from apps.biometric.drivers import validate_settings
from apps.biometric.models import (
    AttendanceDevice,
    AttendanceEvent,
    AttendanceSettings,
    DeviceCommand,
    DeviceProfile,
    DeviceRequestLog,
    DeviceUser,
    StaffBiometricConsent,
)


class DeviceProfileForm(forms.ModelForm):
    class Meta:
        model = DeviceProfile
        fields = "__all__"

    def clean(self):
        cleaned = super().clean()
        driver = cleaned.get("driver") or getattr(self.instance, "driver", "")
        if driver and "settings" in cleaned:
            for message in validate_settings(driver, cleaned.get("settings")):
                self.add_error("settings", message)
        return cleaned


class AttendanceDeviceForm(forms.ModelForm):
    class Meta:
        model = AttendanceDevice
        fields = "__all__"

    def clean(self):
        cleaned = super().clean()
        profile = cleaned.get("profile")
        if profile is not None and "overrides" in cleaned:
            for message in validate_settings(profile.driver, cleaned.get("overrides")):
                self.add_error("overrides", message)
        return cleaned


@admin.register(DeviceProfile)
class DeviceProfileAdmin(admin.ModelAdmin):
    form = DeviceProfileForm
    list_display = ("code", "name", "driver", "is_default", "updated_at")
    list_filter = ("driver", "is_default")


@admin.register(AttendanceDevice)
class AttendanceDeviceAdmin(admin.ModelAdmin):
    form = AttendanceDeviceForm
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


@admin.register(StaffBiometricConsent)
class StaffBiometricConsentAdmin(admin.ModelAdmin):
    list_display = ("user", "tenant", "given_at", "withdrawn_at", "recorded_by")
    search_fields = ("user__login_name", "tenant__slug")
    readonly_fields = [f.name for f in StaffBiometricConsent._meta.fields]

    def has_add_permission(self, request) -> bool:  # recorded by the shop (Admin → Attendance)
        return False
