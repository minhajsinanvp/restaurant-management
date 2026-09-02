from django.contrib import admin

from apps.common.models import SoftDeleteAdminMixin
from apps.orders.models import Order, OrderItem


class RestoreMixin(SoftDeleteAdminMixin):
    actions = ("restore_selected",)

    @admin.action(description="Restore selected (set is_active=True)")
    def restore_selected(self, request, queryset):
        queryset.update(is_active=True)


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    show_change_link = True

    def get_queryset(self, request):
        return OrderItem.all_objects.get_queryset()


@admin.register(Order)
class OrderAdmin(RestoreMixin, admin.ModelAdmin):
    list_display = ("id", "table", "status", "tenant", "placed_at", "is_active")
    list_filter = ("is_active", "status", "tenant")
    search_fields = ("id", "table__name")
    inlines = [OrderItemInline]


@admin.register(OrderItem)
class OrderItemAdmin(RestoreMixin, admin.ModelAdmin):
    list_display = ("name", "order", "qty", "unit_price", "is_active")
    list_filter = ("is_active",)
