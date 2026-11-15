from django.urls import path

from apps.payroll import views

urlpatterns = [
    path("staff/", views.staff_view, name="payroll-staff"),
    path("rates/", views.rates_view, name="payroll-rates"),
    path("rates/<uuid:rate_id>/", views.rate_detail_view, name="payroll-rate-detail"),
    path("sheet/", views.sheet_view, name="payroll-sheet"),
    path("adjustments/", views.adjustments_view, name="payroll-adjustments"),
    path("adjustments/<uuid:adjustment_id>/", views.adjustment_detail_view, name="payroll-adjustment-detail"),
    path("pay/", views.pay_view, name="payroll-pay"),
    # <YYYY-MM>; a bad month answers 400 validation_error (services.sheet_month).
    path("months/<str:month>/lock/", views.month_lock_view, name="payroll-month-lock"),
    path("months/<str:month>/unlock/", views.month_unlock_view, name="payroll-month-unlock"),
    path("payslip/", views.payslip_view, name="payroll-payslip"),
]
