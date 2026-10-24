from django.urls import path

from apps.billing import views

urlpatterns = [
    path("invoices/", views.invoices, name="billing-invoices"),
    # Before the <uuid:invoice_id>/ routes (quick-bill.md).
    path("invoices/unpaid/", views.unpaid_invoices, name="billing-invoices-unpaid"),
    path("invoices/<uuid:invoice_id>/", views.invoice_detail, name="billing-invoice-detail"),
    path("invoices/<uuid:invoice_id>/lines/", views.add_line, name="billing-add-line"),
    path(
        "invoices/<uuid:invoice_id>/payments/",
        views.add_payment,
        name="billing-add-payment",
    ),
    path("invoices/<uuid:invoice_id>/close/", views.close, name="billing-close"),
    path("invoices/<uuid:invoice_id>/settle/", views.settle, name="billing-settle"),
    path(
        "invoices/<uuid:invoice_id>/discard/",
        views.discard,
        name="billing-discard",
    ),
    path(
        "invoices/<uuid:invoice_id>/pricing/",
        views.set_pricing,
        name="billing-set-pricing",
    ),
    path("invoices/<uuid:invoice_id>/receipt/", views.receipt, name="billing-receipt"),
    path(
        "invoices/<uuid:invoice_id>/receipt/print/",
        views.receipt_print,
        name="billing-receipt-print",
    ),
    path("invoices/<uuid:invoice_id>/print/", views.print_bill, name="billing-print"),
    path("invoices/<uuid:invoice_id>/buyer/", views.set_buyer, name="billing-set-buyer"),
    path(
        "invoices/<uuid:invoice_id>/no-charge/",
        views.no_charge,
        name="billing-no-charge",
    ),
]
