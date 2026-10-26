"""``/api/v1/biometric/`` — docs/v2/types/biometric.md § Shop API."""
from django.urls import path

from apps.biometric import views

urlpatterns = [
    path("devices/", views.devices, name="biometric-devices"),
    path("devices/<uuid:device_id>/", views.device_detail, name="biometric-device-detail"),
    path("devices/<uuid:device_id>/commands/", views.device_commands, name="biometric-device-commands"),
    path("devices/<uuid:device_id>/users/", views.device_users, name="biometric-device-users"),
    path("settings/", views.attendance_settings, name="biometric-settings"),
    path("staff/", views.staff, name="biometric-staff"),
    path("staff/<uuid:user_id>/", views.staff_detail, name="biometric-staff-detail"),
    path("staff/<uuid:user_id>/hours/", views.staff_hours, name="biometric-staff-hours"),
    path("events/", views.events, name="biometric-events"),
]
