"""``/api/v1/ops/biometric/`` — biometric.md § Ops / superadmin API (platform superuser only)."""
from django.urls import path

from apps.biometric import ops_views

urlpatterns = [
    path("devices/", ops_views.devices, name="ops-biometric-devices"),
    path("devices/<uuid:device_id>/", ops_views.device_detail, name="ops-biometric-device-detail"),
    path("devices/<uuid:device_id>/log/", ops_views.device_log, name="ops-biometric-device-log"),
    path("devices/<uuid:device_id>/commands/", ops_views.device_commands, name="ops-biometric-device-commands"),
    path("profiles/", ops_views.profiles, name="ops-biometric-profiles"),
    path("profiles/<uuid:profile_id>/", ops_views.profile_detail, name="ops-biometric-profile-detail"),
]
