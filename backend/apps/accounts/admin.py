from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin

from apps.common.models import SoftDeleteAdminMixin

from .models import User


@admin.register(User)
class UserAdmin(SoftDeleteAdminMixin, DjangoUserAdmin):
    ordering = ("username",)
    list_display = ("username", "name", "role", "duty", "tenant", "is_active", "is_staff")
    list_filter = ("is_active", "role", "duty", "tenant")
    search_fields = ("username", "name", "email")

    def get_queryset(self, request):
        return User.all_objects.get_queryset()

    fieldsets = (
        (None, {"fields": ("username", "password", "pin_hash")}),
        ("Profile", {"fields": ("name", "email", "tenant", "role", "duty", "is_active", "is_staff", "is_superuser")}),
        ("Permissions", {"fields": ("groups", "user_permissions")}),
    )
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("username", "name", "password1", "password2", "tenant", "role", "duty", "is_active", "is_staff"),
            },
        ),
    )

    actions = ("restore_selected",)

    @admin.action(description="Restore selected (set is_active=True)")
    def restore_selected(self, request, queryset):
        queryset.update(is_active=True)
