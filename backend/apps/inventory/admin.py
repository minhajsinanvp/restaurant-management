from django.contrib import admin

from apps.inventory.models import (
    RecipeComponent,
    StockItem,
    StockMovement,
    StockReceive,
    StockReceiveLine,
    StockTransfer,
    StockTransferLine,
)


class StockMovementInline(admin.TabularInline):
    model = StockMovement
    extra = 0
    readonly_fields = ("kind", "qty_delta", "qty_after", "reason", "request_id", "created_at")
    can_delete = False


@admin.register(StockItem)
class StockItemAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "sku",
        "unit",
        "qty_on_hand",
        "reorder_level",
        "tenant",
        "is_active",
    )
    list_filter = ("is_active", "unit")
    search_fields = ("name", "sku")
    inlines = [StockMovementInline]


@admin.register(StockMovement)
class StockMovementAdmin(admin.ModelAdmin):
    list_display = ("created_at", "stock_item", "kind", "qty_delta", "qty_after", "tenant")
    list_filter = ("kind",)


@admin.register(RecipeComponent)
class RecipeComponentAdmin(admin.ModelAdmin):
    list_display = ("menu_item", "stock_item", "qty_per_sale", "tenant")
    search_fields = ("menu_item__name", "stock_item__sku")


class StockReceiveLineInline(admin.TabularInline):
    model = StockReceiveLine
    extra = 0
    readonly_fields = ("stock_item", "qty", "unit_cost", "movement")
    can_delete = False


@admin.register(StockReceive)
class StockReceiveAdmin(admin.ModelAdmin):
    list_display = (
        "number",
        "supplier_name",
        "reference",
        "branch",
        "received_at",
        "tenant",
    )
    search_fields = ("number", "supplier_name", "reference")
    inlines = [StockReceiveLineInline]


class StockTransferLineInline(admin.TabularInline):
    model = StockTransferLine
    extra = 0
    readonly_fields = (
        "from_stock_item",
        "to_stock_item",
        "qty",
        "out_movement",
        "in_movement",
    )
    can_delete = False


@admin.register(StockTransfer)
class StockTransferAdmin(admin.ModelAdmin):
    list_display = (
        "number",
        "from_branch",
        "to_branch",
        "transferred_at",
        "tenant",
    )
    search_fields = ("number", "notes")
    inlines = [StockTransferLineInline]
