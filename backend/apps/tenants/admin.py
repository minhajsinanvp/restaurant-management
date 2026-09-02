from django.contrib import admin

from apps.common.models import SoftDeleteAdminMixin
from apps.tenants.models import AuditLog, Tenant


@admin.register(Tenant)
class TenantAdmin(SoftDeleteAdminMixin, admin.ModelAdmin):
    list_display = ("name", "slug", "is_active", "created_at")
    search_fields = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}
    actions = ("restore_selected",)

    @admin.action(description="Restore selected (set is_active=True)")
    def restore_selected(self, request, queryset):
        # queryset from SoftDeleteAdminMixin is all_objects
        queryset.update(is_active=True)


@admin.register(AuditLog)
class AuditLogAdmin(SoftDeleteAdminMixin, admin.ModelAdmin):
    list_display = ("created_at", "tenant", "action", "message", "user", "is_active")
    list_filter = ("is_active", "action", "tenant")
    search_fields = ("message", "action")
    readonly_fields = (
        "id", "tenant", "user", "action", "message", "resource_type",
        "resource_id", "metadata", "ip_address", "created_at",
    )
