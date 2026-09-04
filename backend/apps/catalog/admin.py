from django.contrib import admin

from apps.catalog.models import Category, MenuItem
from apps.common.models import SoftDeleteAdminMixin


@admin.register(Category)
class CategoryAdmin(SoftDeleteAdminMixin, admin.ModelAdmin):
    list_display = ("name", "tenant", "sort_order", "is_active", "updated_at")
    list_filter = ("is_active", "tenant")
    search_fields = ("name",)
    actions = ("restore_selected",)

    @admin.action(description="Restore selected (set is_active=True)")
    def restore_selected(self, request, queryset):
        queryset.update(is_active=True)


@admin.register(MenuItem)
class MenuItemAdmin(SoftDeleteAdminMixin, admin.ModelAdmin):
    list_display = (
        "name",
        "category",
        "tenant",
        "price",
        "price_half",
        "price_three_quarter",
        "price_quarter",
        "available",
        "is_favourite",
        "is_active",
    )
    list_filter = ("is_active", "available", "is_favourite", "tenant")
    search_fields = ("name",)
    actions = ("restore_selected",)

    @admin.action(description="Restore selected (set is_active=True)")
    def restore_selected(self, request, queryset):
        queryset.update(is_active=True)
