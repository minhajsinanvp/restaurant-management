from django.contrib import admin

from apps.common.models import SoftDeleteAdminMixin
from apps.floor.models import DiningTable, FloorArea, RestaurantFloor, TableGroup


class RestoreMixin(SoftDeleteAdminMixin):
    actions = ("restore_selected",)

    @admin.action(description="Restore selected (set is_active=True)")
    def restore_selected(self, request, queryset):
        queryset.update(is_active=True)


@admin.register(RestaurantFloor)
class RestaurantFloorAdmin(RestoreMixin, admin.ModelAdmin):
    list_display = ("name", "tenant", "sort_order", "is_active")
    list_filter = ("is_active", "tenant")


@admin.register(FloorArea)
class FloorAreaAdmin(RestoreMixin, admin.ModelAdmin):
    list_display = ("name", "floor", "tenant", "is_active")
    list_filter = ("is_active", "tenant")


@admin.register(TableGroup)
class TableGroupAdmin(RestoreMixin, admin.ModelAdmin):
    list_display = ("name", "kind", "tenant", "is_active")
    list_filter = ("is_active", "kind", "tenant")


@admin.register(DiningTable)
class DiningTableAdmin(RestoreMixin, admin.ModelAdmin):
    list_display = ("name", "tenant", "status", "seats", "is_active")
    list_filter = ("is_active", "status", "tenant")
    search_fields = ("name",)
