from django.contrib import admin

from apps.core.models import Branch, Plan, PlanFeature, StaffShift, TaxProfile, Tenant, User


@admin.register(Branch)
class BranchAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "tenant", "is_default", "is_active")
    list_filter = ("is_default", "is_active")
    search_fields = ("code", "name", "tenant__slug")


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
    readonly_fields = ("print_agent_token",)


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = ("login_name", "email", "tenant", "role", "is_active", "is_staff")
    list_filter = ("role", "is_active", "is_staff")
    search_fields = ("login_name", "email")
    ordering = ("login_name",)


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
