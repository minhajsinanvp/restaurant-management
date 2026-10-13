from django.urls import path

from apps.audit import views

urlpatterns = [
    path("logs/", views.audit_logs, name="audit-logs"),
]
