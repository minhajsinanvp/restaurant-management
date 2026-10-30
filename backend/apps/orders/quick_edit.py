"""Edit items on a printed (open) bill — quick-bill.md § Edit items on a printed bill.

One call adds and takes off: quick-add's steps for ``add``, then quick-remove's for ``remove``,
then **one** updated pre-bill with the final total. The view runs ``run_quick_edit`` inside
``transaction.atomic()``: any exception (the manager-approval 403 included) rolls the whole edit
back, the added rows too, so a bill is never half changed.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from apps.core.models import Tenant
from apps.orders.models import Order
from apps.orders.quick_remove import run_quick_remove
from apps.orders.quick_sale import run_quick_add


@dataclass
class QuickEditResult:
    order: Order
    invoice_id: UUID
    total_before: Decimal
    total_after: Decimal
    # The updated pre-bill slip queued for the print app, None when nothing was queued.
    pre_bill_job_id: UUID | None = None


def run_quick_edit(request, *, tenant: Tenant, order: Order, data: dict) -> QuickEditResult:
    """Add ``data["add"]`` rows, then take ``data["remove"]`` rows off the order's one open
    bill. Call inside ``transaction.atomic()``.

    Adds run first so the new rows count as staying: swapping every old row for new ones is
    allowed, ``bill_would_be_empty`` only when nothing would stay. Each step keeps its own
    kitchen slip (ADD-ON KOT / CANCEL KOT for fired rows) and audit row (``invoice.add_items``,
    ``invoice.remove_items``); the removal's manager approval (bound to the bill + removed
    value) is still checked last. Neither step prints; ``print_pre_bill`` queues one pre-bill
    at the end.

    Raises whatever ``run_quick_add`` and ``run_quick_remove`` raise (``QuickSaleNotFound``,
    ``BillNotOpen``, ``SplitBill``, ``BillChanged``, ``RemoveRefused``,
    ``ItemUnavailableError``, ``ModifierSelectionError``, ``ManagerApprovalRequired``, a plain
    ``ValueError``)."""
    from apps.billing import selectors as billing_selectors
    from apps.printjobs.services import enqueue_pre_bill_if_enabled

    add = data.get("add") or []
    remove = data.get("remove") or []
    if not add and not remove:
        raise ValueError("Add or take off at least one item.")

    total_before = None
    result = None
    if add:
        result = run_quick_add(
            request, tenant=tenant, order=order, data={"lines": add, "print_pre_bill": False}
        )
        order, total_before = result.order, result.total_before
    if remove:
        result = run_quick_remove(
            request,
            tenant=tenant,
            order=order,
            data={"lines": remove, "reason": data["reason"], "print_pre_bill": False},
        )
        order = result.order
        if total_before is None:
            total_before = result.total_before

    invoice = billing_selectors.get_invoice(tenant, result.invoice_id)
    job = None
    if data.get("print_pre_bill", True):
        job = enqueue_pre_bill_if_enabled(tenant=tenant, invoice=invoice, order=order)
    return QuickEditResult(
        order=order,
        invoice_id=invoice.id,
        total_before=total_before,
        total_after=invoice.total,
        pre_bill_job_id=job.id if job is not None else None,
    )
