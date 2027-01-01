"""Cancel several sent dishes in one go — void-line.md § Cancel several dishes together.

One reason, one manager approval, one CANCEL slip per kitchen. The view runs ``cancel_items``
inside ``transaction.atomic()``: any exception (the approval 403 included) rolls it all back.
"""
from __future__ import annotations

import copy
from decimal import ROUND_HALF_UP, Decimal

from apps.billing.line_discounts import line_discount_amount, line_gross
from apps.core.models import Tenant
from apps.orders.models import Order, OrderLine

_CENT = Decimal("0.01")


class OrderChanged(Exception):
    """A dish is not as the cashier saw it (moved, billed, another quantity) → 409. A repeat of
    a cancel that already went through lands here too, so nothing is cancelled twice."""

    code = "order_changed"
    MESSAGE = "This order just changed. Check the items and cancel again."

    def __init__(self, line_id):
        super().__init__(self.MESSAGE)
        self.details = {"line_id": str(line_id)}


def cancel_items(request, *, tenant: Tenant, order: Order, data: dict) -> Order:
    from apps.audit.services import record_audit
    from apps.core.approvals import Approval, consume_manager_approval
    from apps.orders.services import _refresh_order_status_from_lines, line_needs_void_approval
    from apps.printjobs.services import enqueue_cancel_kot_if_fired

    order = Order.objects.select_for_update().get(pk=order.pk, tenant=tenant)
    if order.status in Order.CLOSED_STATUSES:
        raise ValueError("Cannot cancel items on a closed order")
    ids = [row["line_id"] for row in data["lines"]]
    lines = {
        ln.id: ln
        for ln in OrderLine.objects.for_tenant(tenant)
        .select_for_update()
        .filter(order=order, id__in=ids)
        .order_by("created_at", "id")
    }
    plan: list[tuple[OrderLine, Decimal]] = []
    for row in data["lines"]:
        line = lines.get(row["line_id"])
        if (
            line is None
            or line.invoice_id
            or not line_needs_void_approval(line)
            or line.quantity != row["of"]
            or row["quantity"] > line.quantity
        ):
            raise OrderChanged(row["line_id"])
        line.order = order
        plan.append((line, row["quantity"]))

    value = sum(
        ((qty * ln.unit_price).quantize(_CENT, rounding=ROUND_HALF_UP) for ln, qty in plan),
        Decimal("0.00"),
    )
    approver = consume_manager_approval(
        request, Approval.VOID_LINE, object_id=order.id, amount=value
    )
    reason = data["reason"]
    slips = []
    for line, qty in plan:
        slip = copy.copy(line)  # never saved: the plates taken off, with the status they had
        slip.quantity = qty
        slips.append(slip)
        before, was_status = line.quantity, line.status
        common = {
            "order_id": str(order.id),
            "name": line.name_snapshot,
            "reason": reason,
            "approved_by": str(approver.id),
        }
        if qty == before:
            line.status = OrderLine.Status.VOID
            line.void_reason = reason
            line.save(update_fields=["status", "void_reason", "updated_at"])
            action = "order.line.void"
            payload = {
                **common,
                "quantity": str(before),
                "seat": line.seat or "",
                "was_status": was_status,
            }
        else:
            line.quantity = before - qty
            line.discount_amount = line_discount_amount(
                line.discount_type, line.discount_value, line_gross(line.quantity, line.unit_price)
            )
            line.save(update_fields=["quantity", "discount_amount", "updated_at"])
            action = "order.line.quantity_decrease"
            payload = {
                **common,
                "before_quantity": str(before),
                "after_quantity": str(line.quantity),
                "voided_quantity": str(qty),
                "status": was_status,
            }
        record_audit(
            action=action,
            tenant=tenant,
            actor=request.user,
            object_type="OrderLine",
            object_id=str(line.id),
            request_id=getattr(request, "request_id", None) or "",
            payload=payload,
        )
    _refresh_order_status_from_lines(order)
    enqueue_cancel_kot_if_fired(tenant=tenant, order=order, lines=slips, reason=reason)
    return order
