from django.urls import path

from apps.expenses import views

urlpatterns = [
    path("", views.expenses_view, name="expenses"),
    path("settings/", views.settings_view, name="expenses-settings"),
    path("types/", views.types_view, name="expenses-types"),
    path("types/<uuid:type_id>/", views.type_detail_view, name="expenses-type-detail"),
    path("paid-to/", views.paid_to_view, name="expenses-paid-to"),
    path("report/", views.report_view, name="expenses-report"),
    path("salary-sheet/", views.salary_sheet_view, name="expenses-salary-sheet"),
    path("salary-sheet/<uuid:user_id>/", views.salary_detail_view, name="expenses-salary-detail"),
    path("<uuid:expense_id>/", views.expense_detail_view, name="expense-detail"),
    path("<uuid:expense_id>/cancel/", views.expense_cancel_view, name="expense-cancel"),
    path("<uuid:expense_id>/voucher/", views.expense_voucher_view, name="expense-voucher"),
    path("<uuid:expense_id>/print/", views.expense_print_view, name="expense-print"),
]
