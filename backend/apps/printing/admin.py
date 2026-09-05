from django.contrib import admin

from apps.common.models import SoftDeleteAdminMixin
from apps.printing.models import KitchenStation, PrintJob, Printer


class RestoreMixin(SoftDeleteAdminMixin):
    actions = ("restore_selected",)

    @admin.action(description="Restore selected (set is_active=True)")
    def restore_selected(self, request, queryset):
        queryset.update(is_active=True)


@admin.register(Printer)
class PrinterAdmin(RestoreMixin, admin.ModelAdmin):
    list_display = ("name", "tenant", "host", "port", "connection", "last_seen_at", "is_active")
    list_filter = ("is_active", "tenant", "connection")


@admin.register(KitchenStation)
class KitchenStationAdmin(RestoreMixin, admin.ModelAdmin):
    list_display = ("name", "tenant", "printer", "sort_order", "is_active")
    list_filter = ("is_active", "tenant")


@admin.register(PrintJob)
class PrintJobAdmin(RestoreMixin, admin.ModelAdmin):
    list_display = ("id", "order", "printer", "station", "status", "attempts", "created_at", "is_active")
    list_filter = ("is_active", "status")
