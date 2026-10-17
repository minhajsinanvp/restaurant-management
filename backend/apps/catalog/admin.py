from django.contrib import admin

from apps.catalog.models import (
    Category,
    KitchenNote,
    MenuItem,
    MenuItemModifierGroup,
    MenuItemVariant,
    ModifierGroup,
    ModifierOption,
)


class MenuItemVariantInline(admin.TabularInline):
    model = MenuItemVariant
    extra = 0


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "tenant", "sort_order", "is_active", "has_image")
    list_filter = ("is_active",)
    search_fields = ("name", "slug")

    @admin.display(boolean=True, description="Image")
    def has_image(self, obj: Category) -> bool:
        return bool(obj.image)


@admin.register(MenuItem)
class MenuItemAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "category",
        "base_price",
        "currency_code",
        "tenant",
        "is_active",
        "has_image",
    )
    list_filter = ("is_active", "is_veg")
    search_fields = ("name", "slug")
    inlines = [MenuItemVariantInline]

    @admin.display(boolean=True, description="Image")
    def has_image(self, obj: MenuItem) -> bool:
        return bool(obj.image)


@admin.register(MenuItemVariant)
class MenuItemVariantAdmin(admin.ModelAdmin):
    list_display = ("name", "item", "price", "currency_code", "is_active")


class ModifierOptionInline(admin.TabularInline):
    model = ModifierOption
    extra = 0
    fields = ("name", "price", "sort_order", "is_active")


@admin.register(ModifierGroup)
class ModifierGroupAdmin(admin.ModelAdmin):
    list_display = ("name", "tenant", "min_select", "max_select", "is_active", "sort_order")
    list_filter = ("is_active",)
    search_fields = ("name",)
    inlines = [ModifierOptionInline]


@admin.register(MenuItemModifierGroup)
class MenuItemModifierGroupAdmin(admin.ModelAdmin):
    list_display = ("item", "group", "tenant", "sort_order")


@admin.register(KitchenNote)
class KitchenNoteAdmin(admin.ModelAdmin):
    """Platform view; shops manage presets in /admin/menu (kitchen-notes.md)."""

    list_display = ("text", "tenant", "sort_order", "is_active")
    list_filter = ("is_active",)
    search_fields = ("text",)
