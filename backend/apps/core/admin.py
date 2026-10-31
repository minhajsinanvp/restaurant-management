from django.contrib import admin

from apps.core.models import (
    Branch,
    Plan,
    PlanFeature,
    ShopEnquiry,
    StaffShift,
    TaxProfile,
    Tenant,
    User,
)
from apps.printjobs.tokens import (
    PrintAgentTokenLocked,
    ensure_print_agent_token,
    rotate_print_agent_token,
)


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
    """Read-only: switches change through the ops API so the cascade, stop-first checks
    and audit always apply (plan-modules.md)."""

    list_display = ("plan", "feature_key", "enabled")
    list_filter = ("plan", "enabled")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Tenant)
class TenantAdmin(admin.ModelAdmin):
    list_display = (
        "slug",
        "name",
        "status",
        "plan",
        "currency_code",
        "has_print_token",
        "print_agent_confirmed_at",
    )
    list_filter = ("status",)
    search_fields = ("slug", "name")
    readonly_fields = ("print_agent_token", "print_agent_confirmed_at")
    actions = ("mint_print_agent_token", "rotate_print_agent_token_action")

    @admin.display(boolean=True, description="Print token")
    def has_print_token(self, obj: Tenant) -> bool:
        return bool(obj.print_agent_token)

    @admin.action(description="Mint print-agent token (if missing)")
    def mint_print_agent_token(self, request, queryset):
        n = 0
        for tenant in queryset:
            before = tenant.print_agent_token
            ensure_print_agent_token(tenant)
            if tenant.print_agent_token != before:
                n += 1
        self.message_user(request, f"Minted tokens for {n} shop(s).")

    @admin.action(description="Rotate print-agent token (invalidates cafe config)")
    def rotate_print_agent_token_action(self, request, queryset):
        ok = 0
        locked = 0
        for tenant in queryset:
            try:
                rotate_print_agent_token(tenant)
                ok += 1
            except PrintAgentTokenLocked:
                locked += 1
        msg = f"Rotated {ok} shop(s)."
        if locked:
            msg += (
                f" Skipped {locked} confirmed "
                "(republish in Superadmin → Printer first)."
            )
        self.message_user(request, msg)

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        ensure_print_agent_token(obj)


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
        "removed_at",
    )
    list_filter = ("source",)
    search_fields = ("user__email", "note")

    def get_queryset(self, request):  # removed (hidden) shifts too
        return StaffShift.all_objects.select_related("user", "tenant")


@admin.register(ShopEnquiry)
class ShopEnquiryAdmin(admin.ModelAdmin):
    list_display = (
        "requested_slug",
        "business_name",
        "contact_name",
        "email",
        "status",
        "created_at",
    )
    list_filter = ("status",)
    search_fields = ("requested_slug", "business_name", "email", "contact_name")
    readonly_fields = ("created_at", "updated_at")
