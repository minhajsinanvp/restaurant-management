from django.contrib import admin

from apps.tenants.models import AuditLog, Tenant


@admin.register(Tenant)
class TenantAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "active", "created_at")
    search_fields = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "tenant", "action", "message", "user")
    list_filter = ("action", "tenant")
    search_fields = ("message", "action")
    readonly_fields = (
        "id", "tenant", "user", "action", "message", "resource_type",
        "resource_id", "metadata", "ip_address", "created_at",
    )
