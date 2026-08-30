from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin

from .models import User


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    ordering = ("username",)
    list_display = ("username", "name", "role", "tenant", "active", "is_staff")
    list_filter = ("role", "active", "tenant")
    search_fields = ("username", "name", "email")

    fieldsets = (
        (None, {"fields": ("username", "password", "pin_hash")}),
        ("Profile", {"fields": ("name", "email", "tenant", "role", "active", "is_staff", "is_superuser")}),
        ("Permissions", {"fields": ("groups", "user_permissions")}),
    )
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("username", "name", "password1", "password2", "tenant", "role", "active", "is_staff"),
            },
        ),
    )
