"""``/api/v1/ops/activity/`` — Superadmin Activity (audit.md § Superadmin Activity)."""
from django.urls import path

from apps.audit import ops_views

urlpatterns = [
    path("", ops_views.ops_activity, name="ops-activity"),
]
