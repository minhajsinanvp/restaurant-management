from django.urls import include, path
from rest_framework.routers import DefaultRouter
from rest_framework_simplejwt.views import TokenRefreshView

from apps.accounts.manager_pin import VerifyManagerPinView
from apps.accounts.views import AdminLoginView, MeView, StaffLoginView, SuperAdminLoginView
from apps.billing.views import CloseBillingView, PrintBillView, SettingsView
from apps.catalog.views import CategoryViewSet, MenuItemViewSet
from apps.floor.views import DiningTableViewSet, FloorAreaViewSet, RestaurantFloorViewSet, TableGroupViewSet
from apps.orders.views import OrderViewSet
from apps.printing.views import (
    KitchenStationViewSet,
    PrintJobViewSet,
    PrinterTestView,
    PrinterViewSet,
    StaffViewSet,
)
from apps.reports.views import TodayReportView
from apps.tenants.shop_audit import TenantAuditLogViewSet
from apps.tenants.superadmin_views import SuperAdminLogViewSet, SuperAdminRestaurantViewSet

router = DefaultRouter()
router.register(r"categories", CategoryViewSet, basename="categories")
router.register(r"menu-items", MenuItemViewSet, basename="menu-items")
router.register(r"floors", RestaurantFloorViewSet, basename="floors")
router.register(r"floor-areas", FloorAreaViewSet, basename="floor-areas")
router.register(r"table-groups", TableGroupViewSet, basename="table-groups")
router.register(r"tables", DiningTableViewSet, basename="tables")
router.register(r"orders", OrderViewSet, basename="orders")
router.register(r"staff", StaffViewSet, basename="staff")
router.register(r"printers", PrinterViewSet, basename="printers")
router.register(r"kitchen-stations", KitchenStationViewSet, basename="kitchen-stations")
router.register(r"print-jobs", PrintJobViewSet, basename="print-jobs")
router.register(r"audit-logs", TenantAuditLogViewSet, basename="audit-logs")

superadmin_router = DefaultRouter()
superadmin_router.register(r"restaurants", SuperAdminRestaurantViewSet, basename="superadmin-restaurants")
superadmin_router.register(r"logs", SuperAdminLogViewSet, basename="superadmin-logs")

urlpatterns = [
    path("auth/login", AdminLoginView.as_view(), name="auth-login"),
    path("auth/superadmin-login", SuperAdminLoginView.as_view(), name="auth-superadmin-login"),
    path("auth/staff-login", StaffLoginView.as_view(), name="auth-staff-login"),
    path("auth/verify-manager-pin", VerifyManagerPinView.as_view(), name="auth-verify-manager-pin"),
    path("auth/refresh", TokenRefreshView.as_view(), name="auth-refresh"),
    path("me", MeView.as_view(), name="me"),
    path("billing/close", CloseBillingView.as_view(), name="billing-close"),
    path("billing/print-bill", PrintBillView.as_view(), name="billing-print-bill"),
    path("settings", SettingsView.as_view(), name="settings"),
    path("reports/today", TodayReportView.as_view(), name="reports-today"),
    path("printers/<uuid:pk>/test", PrinterTestView.as_view(), name="printer-test"),
    path("superadmin/", include(superadmin_router.urls)),
    path("", include(router.urls)),
]
