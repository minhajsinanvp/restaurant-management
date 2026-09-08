from django.urls import path

from apps.core import auth_views, staff_views, views

urlpatterns = [
    path("auth/login/", auth_views.login, name="auth-login"),
    path("auth/logout/", auth_views.logout, name="auth-logout"),
    path("auth/me/", auth_views.me, name="auth-me"),
    path("auth/password/", auth_views.change_password, name="auth-password"),
    path("tenant/me/", views.me_tenant, name="tenant-me"),
    path("features/probe/", views.FeatureProbeView.as_view(), name="feature-probe"),
    path("staff/", staff_views.staff_list, name="staff-list"),
    path("staff/<uuid:user_id>/active/", staff_views.staff_active, name="staff-active"),
    path(
        "staff/<uuid:user_id>/password/",
        staff_views.staff_password,
        name="staff-password",
    ),
]
