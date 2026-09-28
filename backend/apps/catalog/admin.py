from django.contrib import admin

from apps.catalog.models import Category, MenuItem, MenuItemVariant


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
