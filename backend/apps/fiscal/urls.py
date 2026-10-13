"""Mounted at /api/v1/billing/ next to apps.billing.urls (config/urls.py)."""
from django.urls import path

from apps.fiscal import views

urlpatterns = [
    path(
        "invoices/<uuid:invoice_id>/credit-notes/",
        views.invoice_credit_notes,
        name="billing-invoice-credit-notes",
    ),
    path(
        "invoices/<uuid:invoice_id>/reprint/",
        views.invoice_reprint,
        name="billing-invoice-reprint",
    ),
    path("credit-notes/", views.credit_notes, name="billing-credit-notes"),
    path(
        "credit-notes/<uuid:note_id>/",
        views.credit_note_detail,
        name="billing-credit-note-detail",
    ),
    path(
        "credit-notes/<uuid:note_id>/receipt/",
        views.credit_note_receipt,
        name="billing-credit-note-receipt",
    ),
    path(
        "credit-notes/<uuid:note_id>/reprint/",
        views.credit_note_reprint,
        name="billing-credit-note-reprint",
    ),
]
