from django.contrib import admin

from apps.orders.models import Order, OrderLine


class OrderLineInline(admin.TabularInline):
    model = OrderLine
    extra = 0
    readonly_fields = ("name_snapshot", "quantity", "unit_price", "status", "kitchen_note")


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = (
        "number", "status", "table_label", "token_number", "tenant", "invoice", "created_at"
    )
    list_filter = ("status",)
    search_fields = ("number", "table_label")
    raw_id_fields = ("taken_by",)  # no all-shops user dropdown
    inlines = [OrderLineInline]


@admin.register(OrderLine)
class OrderLineAdmin(admin.ModelAdmin):
    list_display = ("name_snapshot", "order", "status", "quantity", "unit_price", "tenant")
    list_filter = ("status",)
