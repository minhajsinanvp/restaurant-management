from django.urls import path

from apps.core import (
    auth_views,
    branch_views,
    enquiry_views,
    onboarding_views,
    ops_views,
    shift_views,
    staff_views,
    tax_views,
    views,
)

urlpatterns = [
    path("auth/login/", auth_views.login, name="auth-login"),
    path("auth/logout/", auth_views.logout, name="auth-logout"),
    path("auth/me/", auth_views.me, name="auth-me"),
    path("auth/password/", auth_views.change_password, name="auth-password"),
    path("auth/manager-approval/", auth_views.manager_approval, name="auth-manager-approval"),
    path("auth/manager-pin/", auth_views.manager_pin, name="auth-manager-pin"),
    path("ops/login/", ops_views.ops_login, name="ops-login"),
    path("ops/modules/", ops_views.ops_modules, name="ops-modules"),
    path("ops/tenants/", ops_views.ops_tenants, name="ops-tenants"),
    path(
        "ops/tenants/<uuid:tenant_id>/",
        ops_views.ops_tenant_detail,
        name="ops-tenant-detail",
    ),
    path(
        "ops/tenants/<uuid:tenant_id>/features/",
        ops_views.ops_tenant_features,
        name="ops-tenant-features",
    ),
    path(
        "ops/tenants/<uuid:tenant_id>/preview/",
        ops_views.ops_shop_preview,
        name="ops-shop-preview",
    ),
    path(
        "ops/tenants/<uuid:tenant_id>/owner-password/",
        ops_views.ops_owner_password,
        name="ops-owner-password",
    ),
    path(
        "ops/tenants/<uuid:tenant_id>/print-agent-token/",
        ops_views.ops_print_agent_token,
        name="ops-print-agent-token",
    ),
    path(
        "ops/tenants/<uuid:tenant_id>/seed/",
        ops_views.ops_seed_shop,
        name="ops-seed-shop",
    ),
    path(
        "ops/tenants/<uuid:tenant_id>/clear-demo/",
        ops_views.ops_clear_demo,
        name="ops-clear-demo",
    ),
    path("ops/enquiries/", enquiry_views.ops_enquiries, name="ops-enquiries"),
    path(
        "ops/enquiries/<uuid:enquiry_id>/",
        enquiry_views.ops_enquiry_detail,
        name="ops-enquiry-detail",
    ),
    path(
        "public/shops/<slug:slug>/",
        enquiry_views.public_shop_resolve,
        name="public-shop-resolve",
    ),
    path(
        "public/enquiries/",
        enquiry_views.public_enquiry_create,
        name="public-enquiry-create",
    ),
    path("tenant/me/", views.me_tenant, name="tenant-me"),
    path("tenant/settings/", views.tenant_settings, name="tenant-settings"),
    path("onboarding/", onboarding_views.onboarding_status, name="onboarding-status"),
    path(
        "onboarding/dismiss/",
        onboarding_views.onboarding_dismiss,
        name="onboarding-dismiss",
    ),
    path(
        "onboarding/restore/",
        onboarding_views.onboarding_restore,
        name="onboarding-restore",
    ),
    path("features/probe/", views.FeatureProbeView.as_view(), name="feature-probe"),
    path("branches/", branch_views.branches, name="branches"),
    path("branches/<uuid:branch_id>/", branch_views.branch_detail, name="branch-detail"),
    path(
        "branches/<uuid:branch_id>/default/",
        branch_views.branch_set_default,
        name="branch-default",
    ),
    path("staff/", staff_views.staff_list, name="staff-list"),
    path("staff/<uuid:user_id>/active/", staff_views.staff_active, name="staff-active"),
    path(
        "staff/<uuid:user_id>/password/",
        staff_views.staff_password,
        name="staff-password",
    ),
    path("tax-profiles/", tax_views.tax_profiles, name="tax-profiles"),
    path(
        "tax-profiles/<uuid:profile_id>/",
        tax_views.tax_profile_detail,
        name="tax-profile-detail",
    ),
    path(
        "tax-profiles/<uuid:profile_id>/default/",
        tax_views.tax_profile_set_default,
        name="tax-profile-default",
    ),
    path("shifts/", shift_views.shifts_list, name="shifts-list"),
    path("shifts/me/", shift_views.shift_me, name="shifts-me"),
    path("shifts/clock-in/", shift_views.shift_clock_in, name="shifts-clock-in"),
    path("shifts/clock-out/", shift_views.shift_clock_out, name="shifts-clock-out"),
]
