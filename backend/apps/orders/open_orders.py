"""Open orders screen: every open order with its bill preview, billed in one tap.

Contract: docs/v2/types/quick-bill.md § Open orders screen.

* ``bill_previews`` — the bill ``create_invoice_from_order`` (all lines) would make right
  now, per order, priced by the same code as the real bill: ``order_bill_fields`` /
  ``order_line_bill_fields`` → ``billing.services.new_invoice`` / ``new_invoice_line``
  (unsaved) → ``billing.legal.price_invoice`` (the pure ``pricing.price_bill`` that every
  real recalculation runs). No row is written, nothing is locked.
* ``order_bill_preview`` / ``order_totals`` — the same preview for one order
  (``GET /orders/<id>/bill-preview/``) and per active order with its open bills' amount due
  (``GET /orders/totals/``); quick-bill.md § Bill preview and table totals.
* ``run_checkout`` — quick sale's steps 4.1–4.5 on an order that already exists, reusing
  ``quick_sale``'s helpers (kitchen rule, total check, pre-bill, pay + close).
"""
from __future__ import annotations

from decimal import Decimal

from apps.audit.services import request_actor
from apps.core.models import Branch, Tenant
from apps.orders.models import Order, OrderLine
from apps.orders.quick_sale import (
    BILL,
    QuickSaleResult,
    check_expected_total,
    kitchen_in_use,
    pay_and_close,
    print_pre_bill,
)
from apps.orders.services import (
    create_invoice_from_order,
    order_bill_fields,
    order_line_bill_fields,
    send_to_kitchen,
)

NOTHING_TO_BILL = "Nothing to bill on this order"


def _default_branch(tenant: Tenant) -> Branch | None:
    """The branch ``create_invoice`` falls back to for an order without one (read only:
    the preview never creates a branch)."""
    return (
        Branch.objects.filter(tenant=tenant, is_default=True, is_active=True)
        .order_by("created_at")
        .first()
    )


def bill_previews(tenant: Tenant, orders: list[Order]) -> dict:
    """``{order.id: preview | None}`` for orders loaded by
    ``selectors.open_orders_without_bill`` (lines with menu item, tax profile and variant;
    branch). ``preview``: the money fields of the bill a ``POST /orders/<id>/bill/`` (all
    lines) would make now (Decimals + ``currency_code``); ``None`` when no line is billable.

    Queries: at most one for the shop's fallback tax rate and one for the default branch
    (only for an order without a branch), whatever the number of orders."""
    from apps.billing.legal import price_invoice
    from apps.billing.services import new_invoice, new_invoice_line
    from apps.core.tax_services import resolve_tax_rate, shop_tax_rate

    previews: dict = {}
    shop_rate = None
    fallback_branch: list = []
    for order in orders:
        # Billable = what ``create_invoice_from_order`` takes: non-void, not on a bill, in
        # its order (created_at, id).
        lines = sorted(
            (
                ln
                for ln in order.lines.all()
                if ln.status != OrderLine.Status.VOID and ln.invoice_id is None
            ),
            key=lambda ln: (ln.created_at, ln.id),
        )
        if not lines:
            previews[order.id] = None
            continue
        if shop_rate is None:
            shop_rate = shop_tax_rate(tenant)
        fields = order_bill_fields(tenant=tenant, order=order)
        if fields["branch"] is None:
            if not fallback_branch:
                fallback_branch.append(_default_branch(tenant))
            fields["branch"] = fallback_branch[0]
        invoice = new_invoice(tenant=tenant, **fields)
        bill_lines = [
            new_invoice_line(
                tenant=tenant,
                invoice=invoice,
                tax_rate=resolve_tax_rate(
                    tenant=tenant, menu_item=ln.menu_item, shop_rate=shop_rate
                ),
                **order_line_bill_fields(ln),
            )
            for ln in lines
        ]
        priced = price_invoice(invoice, bill_lines)
        bill = priced.bill
        previews[order.id] = {
            "subtotal": bill.subtotal,
            "line_discount_amount": priced.line_discount_amount,
            "no_charge_amount": priced.no_charge_amount,
            "packing_charge_amount": bill.packing_charge_amount,
            "service_charge_amount": bill.service_charge_amount,
            "tax_amount": bill.tax_amount,
            "round_off": bill.round_off,
            "total": bill.total,
            "currency_code": invoice.currency_code,
        }
    return previews


# --- bill preview and table totals (quick-bill.md § Bill preview and table totals) ------

ZERO = Decimal("0.00")


def order_bill_preview(tenant: Tenant, order: Order) -> dict | None:
    """``GET /orders/<id>/bill-preview/``: the bill ``POST /orders/<id>/bill/`` would make now
    from the order's unbilled non-void lines (``bill_previews``); ``None`` when nothing is
    unbilled or the order is closed (billed / cancelled / merged). ``order`` loaded by
    ``selectors.order_for_bill_preview``."""
    if order.status in Order.CLOSED_STATUSES:
        return None
    return bill_previews(tenant, [order])[order.id]


def order_totals(tenant: Tenant, orders: list[Order]) -> list[dict]:
    """``GET /orders/totals/`` rows, in ``orders``' order (loaded by
    ``selectors.active_orders_for_totals``):

    * ``unbilled_total`` — ``bill_previews`` total of the unbilled non-void lines, 0.00 if none;
    * ``bill_due`` — Σ ``amount_due`` of the order's open bills: its own ``invoice`` and the
      bills its lines are on (``services._open_invoice_ids``' rule), 0.00 if none;
    * ``bill_printed`` — one of those open bills was printed for the guest (pre-bill marker).

    Queries: ``bill_previews``' (≤ 2) + two for the open bills and their payments, whatever
    the number of orders."""
    from apps.billing.selectors import open_invoice_states

    previews = bill_previews(tenant, orders)
    bills_of: dict = {}
    for order in orders:
        ids = {ln.invoice_id for ln in order.lines.all() if ln.invoice_id}
        if order.invoice_id:
            ids.add(order.invoice_id)
        bills_of[order.id] = ids
    states = open_invoice_states(tenant, set().union(*bills_of.values()))
    rows = []
    for order in orders:
        preview = previews[order.id]
        rows.append(
            {
                "order_id": order.id,
                "unbilled_total": preview["total"] if preview else ZERO,
                "bill_due": sum((states[i][0] for i in bills_of[order.id] if i in states), ZERO),
                "bill_printed": any(states[i][1] for i in bills_of[order.id] if i in states),
                "currency_code": preview["currency_code"] if preview else tenant.currency_code,
            }
        )
    return rows


class AlreadyBilled(Exception):
    """The order is closed (billed / cancelled / merged) or already has a bill (its own or a
    non-void line's) → 409 ``already_billed``."""

    code = "already_billed"

    def __init__(self, order: Order, invoice_id):
        if order.status == Order.Status.CANCELLED:
            message = "This order was cancelled."
        elif order.status == Order.Status.MERGED:
            message = "This order was merged into another ticket."
        else:
            message = "This order already has a bill. Find it in Unpaid bills or the bill list."
        super().__init__(message)
        self.details = {"invoice_id": str(invoice_id) if invoice_id else None}


def run_checkout(request, *, tenant: Tenant, order: Order, data: dict) -> QuickSaleResult:
    """Bill an existing order (``action: "bill"``: open bill + pre-bill) or bill, pay and
    close it (``"pay"``). Call inside ``transaction.atomic()``: any exception rolls the whole
    checkout back (KOT, fired lines, bill, payment, audits, print jobs).

    Raises ``AlreadyBilled``, ``TotalChanged``, ``InvoiceNotOpen`` / ``IdempotencyConflict``,
    ``QuickSaleBillingError`` or a plain ``ValueError`` (nothing to bill, stock …)."""
    from apps.billing import selectors as billing_selectors

    if order.tenant_id != tenant.id:
        raise ValueError("Order tenant mismatch")
    # The order lock first: every path that bills or moves its lines takes it, so the checks
    # below hold until commit. A new bill is invisible to others until then, so locking it
    # later (pay / close) cannot deadlock with them.
    order = Order.objects.select_for_update().get(pk=order.pk, tenant=tenant)
    active = list(
        order.lines.exclude(status=OrderLine.Status.VOID).only("id", "status", "invoice_id")
    )
    billed_on = order.invoice_id or next(
        (ln.invoice_id for ln in active if ln.invoice_id), None
    )
    if order.status in Order.CLOSED_STATUSES or billed_on:
        raise AlreadyBilled(order, billed_on)
    if not active:
        raise ValueError(NOTHING_TO_BILL)

    if kitchen_in_use(tenant) and any(ln.status == OrderLine.Status.PENDING for ln in active):
        # Only the lines not sent yet (a KOT for those, like Send to kitchen); lines already
        # in the kitchen are left alone.
        send_to_kitchen(
            tenant=tenant, order=order, audit=True, actor=request_actor(request),
            request_id=getattr(request, "request_id", "") or "",
        )
    order = create_invoice_from_order(tenant=tenant, order=order)
    invoice = billing_selectors.get_invoice(tenant, order.invoice_id)
    check_expected_total(invoice, data["expected_total"])

    if data["action"] == BILL:
        print_pre_bill(tenant=tenant, invoice=invoice, order=order)
        return QuickSaleResult(order=order, invoice_id=invoice.id)

    closed = pay_and_close(
        request, tenant=tenant, invoice=invoice, data=data, key=f"checkout:{invoice.id}"
    )
    return QuickSaleResult(
        order=order,
        invoice_id=closed.id,
        bill_print_skipped=bool(getattr(closed, "bill_print_skipped", False)),
    )
