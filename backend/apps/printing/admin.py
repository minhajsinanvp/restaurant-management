from django.contrib import admin

from apps.common.models import SoftDeleteAdminMixin
from apps.printing.models import PrintJob, Printer


class RestoreMixin(SoftDeleteAdminMixin):
    actions = ("restore_selected",)

    @admin.action(description="Restore selected (set is_active=True)")
    def restore_selected(self, request, queryset):
        queryset.update(is_active=True)


@admin.register(Printer)
class PrinterAdmin(RestoreMixin, admin.ModelAdmin):
    list_display = ("name", "tenant", "host", "port", "is_active")
    list_filter = ("is_active", "tenant")


@admin.register(PrintJob)
class PrintJobAdmin(RestoreMixin, admin.ModelAdmin):
    list_display = ("id", "order", "printer", "status", "created_at", "is_active")
    list_filter = ("is_active", "status")
