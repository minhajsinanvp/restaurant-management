from django.contrib import admin

from apps.core.models import Plan, PlanFeature, StaffShift, TaxProfile, Tenant, User


@admin.register(Plan)
class PlanAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "is_active")
    search_fields = ("code", "name")


@admin.register(PlanFeature)
class PlanFeatureAdmin(admin.ModelAdmin):
    list_display = ("plan", "feature_key", "enabled")
    list_filter = ("plan", "enabled")


@admin.register(Tenant)
class TenantAdmin(admin.ModelAdmin):
    list_display = ("slug", "name", "status", "plan", "currency_code")
    list_filter = ("status",)
    search_fields = ("slug", "name")


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = ("email", "tenant", "role", "is_active", "is_staff")
    list_filter = ("role", "is_active", "is_staff")
    search_fields = ("email",)
    ordering = ("email",)


@admin.register(TaxProfile)
class TaxProfileAdmin(admin.ModelAdmin):
    list_display = (
        "code",
        "name",
        "tenant",
        "rate_percent",
        "is_default",
        "is_active",
    )
    list_filter = ("is_default", "is_active")
    search_fields = ("code", "name")


@admin.register(StaffShift)
class StaffShiftAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "tenant",
        "clocked_in_at",
        "clocked_out_at",
        "source",
    )
    list_filter = ("source",)
    search_fields = ("user__email", "note")
