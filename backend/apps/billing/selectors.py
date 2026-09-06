from __future__ import annotations

from uuid import UUID

from apps.billing.models import Invoice
from apps.core.models import Tenant


def list_invoices(tenant: Tenant, *, status: str | None = None):
    qs = Invoice.objects.for_tenant(tenant).prefetch_related("lines", "payments")
    if status:
        qs = qs.filter(status=status)
    return qs


def get_invoice(tenant: Tenant, invoice_id: UUID) -> Invoice | None:
    return (
        Invoice.objects.for_tenant(tenant)
        .prefetch_related("lines", "payments")
        .filter(pk=invoice_id)
        .first()
    )
