"""Empty orders — quick-bill.md § Leaving an empty bill.

A ticket left with no items (opened from + Takeaway or a free table, or every item removed)
is not kept as an open order. ``POST /orders/<id>/drop-empty/`` (the ticket calls it on the
way out) settles it in one transaction:

- **Never used** — still ``open``, nothing ever went to the kitchen, no print job, no bill:
  the order is removed outright (no "cancelled" row in staff sales / day close), the table
  is free again, and its takeaway token goes back on the roll when no later token was
  handed out that business day (``give_back_token``). An audit row keeps the trace.
- **Used** — a KOT went out (or a slip was printed, tables were joined into it) and then
  every item was voided: a real cancel, reason "No items left". Each void already had its
  own approval and CANCEL KOT, so there is nothing left to approve.
"""
from __future__ import annotations

from apps.core.models import Tenant
from apps.orders import tokens
from apps.orders.models import Order, OrderLine

NO_ITEMS_LEFT = "No items left"


class DropRefused(ValueError):
    """404 ``not_found``; 409 ``not_empty`` / ``order_closed`` / ``has_bill``."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def give_back_token(*, tenant: Tenant, order: Order) -> bool:
    """Put ``order``'s token back on the roll when it is still the last one handed out on
    today's business date (takeaway-tokens.md § Given back). Never a token from an older
    day, never one with a later token after it (the next guest must not get 2 after 3).
    Runs inside the caller's transaction (the counter row stays locked until commit)."""
    if not order.token_number or not order.token_business_date or not order.branch_id:
        return False
    if order.token_business_date != tokens.token_business_date(tenant):
        return False
    seq = tokens.lock_token_sequence(
        tenant=tenant, branch=order.branch, business_date=order.token_business_date
    )
    if seq.last_value != order.token_number:
        return False
    # last 1 → 0 also covers a day that wrapped at token_max: the next token is 1 again.
    seq.last_value = order.token_number - 1
    seq.save(update_fields=["last_value", "updated_at"])
    return True


def _was_used(order: Order, lines: list[OrderLine]) -> bool:
    """Anything a guest, the kitchen or a printer may have seen."""
    if order.status != Order.Status.OPEN:  # send_to_kitchen moves it on; voids never move it back
        return True
    if any(line.sent_at for line in lines):
        return True
    if order.print_jobs.exists():  # KOT, pre-bill or bill slip
        return True
    return order.merged_orders.exists() or order.table_links.exists()


def drop_empty_order(*, tenant: Tenant, order_id, actor=None, request_id: str = "") -> dict:
    """Remove or cancel the empty order ``order_id`` (module docstring). Call inside
    ``transaction.atomic()``. Returns ``{"result": "removed" | "cancelled",
    "token_returned": bool}``."""
    from apps.audit.services import record_audit
    from apps.orders.services import cancel_order
    from apps.tables.models import Table
    from apps.tables.services import order_table_ids, release_table_if_idle

    # Locked: a dish added on another device right now waits, then finds the order gone
    # (or this call finds the dish and refuses with not_empty).
    order = (
        Order.objects.for_tenant(tenant).select_for_update().filter(pk=order_id).first()
    )
    if order is None:
        raise DropRefused("not_found", "Order not found")
    if order.status not in Order.ACTIVE_STATUSES:
        raise DropRefused("order_closed", "This order is already closed.")
    lines = list(order.lines.all())
    if any(line.status != OrderLine.Status.VOID for line in lines):
        raise DropRefused("not_empty", "This order still has items.")
    if order.invoice_id or any(line.invoice_id for line in lines):
        raise DropRefused("has_bill", "This order has a bill.")

    if _was_used(order, lines):
        cancel_order(
            tenant=tenant, order=order, reason=NO_ITEMS_LEFT, actor=actor, request_id=request_id
        )
        return {"result": "cancelled", "token_returned": False}

    table_ids = order_table_ids(order)
    token_returned = give_back_token(tenant=tenant, order=order)
    record_audit(
        action="order.drop_empty",
        tenant=tenant,
        actor=actor,
        object_type="Order",
        object_id=str(order.id),
        request_id=request_id or "",
        payload={
            "number": order.number,
            "table_label": order.table_label,
            "token_number": order.token_number,
            "token_returned": token_returned,
            "removed_lines": [
                {"name": line.name_snapshot, "quantity": str(line.quantity)} for line in lines
            ],
        },
    )
    order.delete()
    for table in Table.objects.for_tenant(tenant).filter(pk__in=table_ids).order_by("id"):
        release_table_if_idle(tenant=tenant, table=table)
    return {"result": "removed", "token_returned": token_returned}
