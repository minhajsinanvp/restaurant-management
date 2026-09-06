from django.contrib import admin

from apps.audit.models import AuditLog


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "action", "object_type", "object_id", "tenant", "request_id")
    list_filter = ("action",)
    search_fields = ("object_id", "request_id", "action")
    readonly_fields = (
        "id",
        "tenant",
        "actor",
        "action",
        "object_type",
        "object_id",
        "request_id",
        "payload",
        "created_at",
    )
