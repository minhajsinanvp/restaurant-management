from django.conf import settings
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.static import serve

from apps.core.health import health_ready
from apps.core.module_gates import install_module_gates
from apps.core.views import health

urlpatterns = [
    path("admin/", admin.site.urls),
    # Liveness (no DB) and readiness (DB + Redis + migrations): docs/v2/types/api-envelope.md
    path("health/", health, name="health"),
    path("health/ready/", health_ready, name="health-ready"),
    # Superadmin biometric devices / profiles (biometric.md § Ops) — before the generic api/v1/.
    path("api/v1/ops/biometric/", include("apps.biometric.ops_urls")),
    # Superadmin Activity: every shop's audit log as plain rows (audit.md § Superadmin Activity).
    path("api/v1/ops/activity/", include("apps.audit.ops_urls")),
    # Superadmin expense voucher switch (expenses.md § Voucher slip).
    path("api/v1/ops/tenants/<uuid:tenant_id>/expenses/", include("apps.expenses.ops_urls")),
    path("api/v1/", include("apps.core.urls")),
    path("api/v1/catalog/", include("apps.catalog.urls")),
    path("api/v1/inventory/", include("apps.inventory.urls")),
    path("api/v1/billing/", include("apps.billing.urls")),
    # Credit notes + reprint (apps.fiscal) share the /billing/ prefix.
    path("api/v1/billing/", include("apps.fiscal.urls")),
    path("api/v1/tables/", include("apps.tables.urls")),
    path("api/v1/orders/", include("apps.orders.urls")),
    path("api/v1/reporting/", include("apps.reporting.urls")),
    path("api/v1/print-jobs/", include("apps.printjobs.urls")),
    path("api/v1/sync/", include("apps.sync.urls")),
    path("api/v1/audit/", include("apps.audit.urls")),
    path("api/v1/cashdesk/", include("apps.cashdesk.urls")),
    path("api/v1/biometric/", include("apps.biometric.urls")),
    path("api/v1/expenses/", include("apps.expenses.urls")),
    path("api/v1/payroll/", include("apps.payroll.urls")),
    path("api/v1/production/", include("apps.production.urls")),
    # Attendance devices (eSSL / ZKTeco push) — fixed firmware paths, plain HTTP: biometric.md
    path("iclock/", include("apps.biometric.iclock_urls")),
]

# Uploaded media (FileSystemStorage). In production Caddy serves /media/ straight from the
# shared volume (deploy/Caddyfile.example) and Django must not: SERVE_MEDIA defaults to
# ``not PRODUCTION`` (config/settings.py; DJANGO_SERVE_MEDIA=1 is a temporary escape hatch).
# static() is a no-op when DEBUG=False, so serve() is mounted explicitly for dev.
if getattr(settings, "SERVE_MEDIA", False):
    urlpatterns += [
        re_path(
            r"^media/(?P<path>.*)$",
            serve,
            {"document_root": settings.MEDIA_ROOT},
        ),
    ]

# Module switches: every gated endpoint gets ``HasPlanFeature`` + its ``required_feature``
# from one map (plan-modules.md § Server gating map).
install_module_gates(urlpatterns)
