"""Remove items from a printed (open) bill — quick-bill.md § Remove items from a printed bill.

The mirror of quick-add: rows come off the order's one open bill and its order lines in one
transaction. The view runs ``run_quick_remove`` inside ``transaction.atomic()``: any exception
(the manager-approval 403 included) rolls the whole change back, print jobs and audit too.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from apps.billing.line_discounts import line_discount_amount, line_gross
from apps.core.models import Tenant
from apps.orders.models import Order, OrderLine
from apps.orders.quick_sale import BillNotOpen, SplitBill

_CENT = Decimal("0.01")


class BillChanged(Exception):
    """A row is no longer on the bill, or has fewer than asked → 409 ``bill_changed``."""

    code = "bill_changed"
    MESSAGE = "This bill just changed. Open it again."

    def __init__(self, invoice_line_id):
        super().__init__(self.MESSAGE)
        self.details = {"invoice_line_id": str(invoice_line_id)}


class RemoveRefused(ValueError):
    """400 with ``code``: ``bill_would_be_empty`` / ``line_not_linked`` / ``billing_error``."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


WOULD_BE_EMPTY = (
    "That takes every item off the bill. To cancel the whole bill, open the ticket and "
    "cancel the order."
)
NOT_LINKED = "This item can't be removed here. Fix it on the ticket."

#: The kitchen already has these (a CANCEL KOT tells it); pending lines never printed.
_FIRED = (OrderLine.Status.PREPARING, OrderLine.Status.READY, OrderLine.Status.SERVED)


@dataclass
class QuickRemoveResult:
    order: Order
    invoice_id: UUID
    total_before: Decimal
    total_after: Decimal


def removed_value(rows) -> Decimal:
    """Σ round2(quantity × unit_price) of ``(invoice line, quantity)`` rows: the figure the
    manager approval is bound to (before tax, discounts and packing; the POS sums the same)."""
    return sum(
        ((qty * line.unit_price).quantize(_CENT, rounding=ROUND_HALF_UP) for line, qty in rows),
        Decimal("0.00"),
    )


def run_quick_remove(request, *, tenant: Tenant, order: Order, data: dict) -> QuickRemoveResult:
    """Take rows off the order's one open bill. Call inside ``transaction.atomic()``.

    Locks: the order's open bills, then the order (as quick-add), then the bill rows and their
    order lines. A whole row: the bill line goes, the order line turns ``void`` (reason, no
    bill). Part of a row: both lose the quantity. Then: recalculate, refresh the order status,
    manager approval (``remove_bill_items``, bound to the bill + removed value), CANCEL KOT for
    rows the kitchen had, the updated pre-bill when asked, audit ``invoice.remove_items``.

    Raises ``BillNotOpen``, ``SplitBill``, ``BillChanged``, ``RemoveRefused``,
    ``ManagerApprovalRequired`` or a plain ``ValueError`` (refresh)."""
    from apps.audit.services import audit_request
    from apps.billing import selectors as billing_selectors
    from apps.billing.models import InvoiceLine
    from apps.billing.services import (
        invoice_amount_paid,
        mark_pre_bill_printed,
        recalculate_invoice,
    )
    from apps.core.approvals import Approval, consume_manager_approval
    from apps.orders.services import (
        _refresh_order_status_from_lines,
        assert_open_invoices_locked,
        lock_order_open_invoices,
    )
    from apps.printjobs.services import enqueue_cancel_kot_if_fired

    if order.tenant_id != tenant.id:
        raise ValueError("Order tenant mismatch")
    locked = lock_order_open_invoices(tenant, order.id)
    order = Order.objects.select_for_update().get(pk=order.pk, tenant=tenant)
    invoices = [] if order.status in Order.CLOSED_STATUSES else assert_open_invoices_locked(
        tenant, order, locked
    )
    if not invoices:
        linked = billing_selectors.get_invoice(tenant, order.invoice_id) if order.invoice_id else None
        raise BillNotOpen(order, linked.status if linked is not None else None)
    if len(invoices) > 1:
        raise SplitBill(invoices)
    invoice = invoices[0]
    total_before = invoice.total

    bill_lines = {
        line.id: line
        for line in InvoiceLine.objects.for_tenant(tenant)
        .select_for_update()
        .filter(invoice=invoice)
        .order_by("created_at", "id")
    }
    plan: list[tuple[InvoiceLine, Decimal]] = []
    for row in data["lines"]:
        line = bill_lines.get(row["invoice_line_id"])
        if line is None:
            raise BillChanged(row["invoice_line_id"])
        if line.order_line_id is None:
            raise RemoveRefused("line_not_linked", NOT_LINKED)
        if row["quantity"] > line.quantity:
            raise BillChanged(line.id)
        plan.append((line, row["quantity"]))
    order_lines = {
        ol.id: ol
        for ol in OrderLine.objects.for_tenant(tenant)
        .select_for_update()
        .filter(pk__in=[line.order_line_id for line, _qty in plan])
    }
    for line, qty in plan:
        ol = order_lines.get(line.order_line_id)
        if (
            ol is None
            or ol.order_id != order.id
            or ol.invoice_id != invoice.id
            or ol.status == OrderLine.Status.VOID
            or qty > ol.quantity
        ):
            raise BillChanged(line.id)
    whole = {line.id for line, qty in plan if qty == line.quantity}
    if len(bill_lines) == len(whole):
        raise RemoveRefused("bill_would_be_empty", WOULD_BE_EMPTY)

    reason = data["reason"][:255]
    kot_lines: list[OrderLine] = []
    was_status: dict = {}
    removed: list[dict] = []
    for line, qty in plan:
        ol = order_lines[line.order_line_id]
        was_status[ol.id] = ol.status
        removed.append(
            {
                "invoice_line_id": str(line.id),
                "order_line_id": str(ol.id),
                "name": line.name_snapshot,
                "quantity_before": str(line.quantity),
                "quantity_removed": str(qty),
                "was_status": ol.status,
            }
        )
        if line.id in whole:
            line.delete()
            ol.status = OrderLine.Status.VOID
            ol.void_reason = reason
            ol.invoice = None
            ol.save(update_fields=["status", "void_reason", "invoice", "updated_at"])
            kot_lines.append(ol)
        else:
            line.quantity -= qty
            line.save(update_fields=["quantity", "updated_at"])  # re-priced by the recalc
            ol.quantity -= qty
            # Item adjustment follows qty, as ``set_line_quantity`` (line-discounts.md).
            ol.discount_amount = line_discount_amount(
                ol.discount_type, ol.discount_value, line_gross(ol.quantity, ol.unit_price)
            )
            ol.save(update_fields=["quantity", "discount_amount", "updated_at"])
            cancelled = copy.copy(ol)  # the KOT shows only what came off
            cancelled.quantity = qty
            kot_lines.append(cancelled)

    invoice = recalculate_invoice(invoice)
    paid = invoice_amount_paid(invoice)
    if paid > invoice.total:
        raise RemoveRefused(
            "billing_error",
            f"New total {invoice.total} would be below the {paid} already paid.",
        )
    _refresh_order_status_from_lines(order)

    value = removed_value(plan)
    # Last check: a 403 rolls all of the above back and a refused body never uses the token.
    approver = consume_manager_approval(
        request, Approval.REMOVE_BILL_ITEMS, object_id=invoice.id, amount=value
    )

    enqueue_cancel_kot_if_fired(
        tenant=tenant, order=order, lines=kot_lines, was_status=was_status, reason=reason
    )
    invoice = billing_selectors.get_invoice(tenant, invoice.id)
    if data.get("print_pre_bill", True):
        from apps.printjobs.services import enqueue_pre_bill_if_enabled

        if enqueue_pre_bill_if_enabled(tenant=tenant, invoice=invoice, order=order):
            mark_pre_bill_printed(tenant=tenant, invoice=invoice)

    audit_request(
        request,
        action="invoice.remove_items",
        object_type="Invoice",
        object_id=str(invoice.id),
        payload={
            "order_id": str(order.id),
            "reason": reason,
            "lines": removed,
            "removed_value": str(value),
            "total_before": str(total_before),
            "total_after": str(invoice.total),
        },
        approver=approver,
    )
    return QuickRemoveResult(
        order=order,
        invoice_id=invoice.id,
        total_before=total_before,
        total_after=invoice.total,
    )
