from django.contrib import admin

from apps.billing.models import Payment, RestaurantSettings
from apps.common.models import SoftDeleteAdminMixin


class RestoreMixin(SoftDeleteAdminMixin):
    actions = ("restore_selected",)

    @admin.action(description="Restore selected (set is_active=True)")
    def restore_selected(self, request, queryset):
        queryset.update(is_active=True)


@admin.register(RestaurantSettings)
class RestaurantSettingsAdmin(RestoreMixin, admin.ModelAdmin):
    list_display = (
        "restaurant_name",
        "tenant",
        "tax_percent",
        "cgst_percent",
        "sgst_percent",
        "tax_inclusive",
        "is_active",
    )
    list_filter = ("is_active", "tax_inclusive")


@admin.register(Payment)
class PaymentAdmin(RestoreMixin, admin.ModelAdmin):
    list_display = ("order", "amount", "method", "paid_at", "is_active")
    list_filter = ("is_active", "method")
