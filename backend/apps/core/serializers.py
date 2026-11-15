from __future__ import annotations

from rest_framework import serializers

from apps.core.models import Plan, PlanFeature, Tenant, User


class PlanSerializer(serializers.ModelSerializer):
    class Meta:
        model = Plan
        fields = ("id", "code", "name", "is_active")


class PlanFeatureSerializer(serializers.ModelSerializer):
    class Meta:
        model = PlanFeature
        fields = ("id", "plan", "feature_key", "enabled")


class TenantSerializer(serializers.ModelSerializer):
    plan_code = serializers.CharField(source="plan.code", read_only=True, allow_null=True)

    class Meta:
        model = Tenant
        fields = (
            "id",
            "slug",
            "name",
            "status",
            "plan",
            "plan_code",
            "timezone",
            "day_end_hour",  # business-day.md (web: business "today", Sales by hour order)
            "currency_code",
            "print_bill_on_close",
            "paid_bill_print",  # quick-bill.md § Printing when a bill is paid
            "print_kot_on_send",
            "print_job_timeout_seconds",
            "waiters_can_bill",
            "packing_charge_enabled",  # packing-charge.md (POS shows the Parcel chip)
            "prices_include_tax",  # tax-profile.md § Tax-inclusive prices
            "tokens_enabled",  # takeaway-tokens.md
            "token_max",
            "trial_ends_at",
            "created_at",
        )
        read_only_fields = ("id", "created_at")


class UserSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source="login_name", read_only=True)
    has_manager_pin = serializers.SerializerMethodField()
    display_name = serializers.CharField(read_only=True)

    class Meta:
        model = User
        fields = (
            "id",
            "username",
            "email",
            "role",
            "is_active",
            "tenant",
            "biometric_ref",
            "date_joined",
            "has_manager_pin",
            # staff.md § Staff with no login
            "full_name",
            "phone",
            "job_title",
            "can_sign_in",
            "display_name",
        )
        read_only_fields = (
            "id", "date_joined", "biometric_ref", "full_name", "phone", "job_title", "can_sign_in",
            "display_name",
        )

    def get_has_manager_pin(self, obj) -> bool:
        return bool(obj.manager_pin)


class StaffRefSerializer(serializers.ModelSerializer):
    """``StaffRef {id, username, role}`` (staff-sales.md) — who took an order / bill /
    payment. ``username`` is the shop-facing handle (``login_name``), as in ``UserSerializer``."""

    username = serializers.CharField(source="login_name", read_only=True)

    class Meta:
        model = User
        fields = ("id", "username", "role")
        read_only_fields = fields
