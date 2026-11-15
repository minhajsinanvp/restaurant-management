from django.urls import path

from apps.reporting import views

urlpatterns = [
    path("day/", views.day_report, name="reporting-day"),
    path("statement/print/", views.statement_print, name="reporting-statement-print"),
    path("item-profit/", views.item_profit_report, name="reporting-item-profit"),
    path("open-orders/", views.open_orders_report, name="reporting-open-orders"),
    path("orders/", views.orders_history_report, name="reporting-orders"),
    path("service-speed/", views.service_speed_report, name="reporting-service-speed"),
    path("promoted/", views.promoted_report, name="reporting-promoted"),
    path("staff/", views.staff_report, name="reporting-staff"),
    path("staff/me/", views.staff_my_day, name="reporting-staff-me"),
]
