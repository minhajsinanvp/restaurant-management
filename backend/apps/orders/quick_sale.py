"""Quick bill (counter mode): one call makes the order, bills it and pays + closes it.

Contract: docs/v2/types/quick-bill.md. Only orchestration lives here; every step is an
existing service (``create_order``, ``add_order_line``, ``send_to_kitchen``,
``create_invoice_from_order``, ``record_payment``, ``close_invoice``) with the same audits
and print jobs as the separate POS calls. The view runs ``run_quick_sale`` inside one
``transaction.atomic()``: any exception raised here rolls the whole sale back (order,
token, lines, KOT, bill, payment, audits, print jobs).
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from django.db import IntegrityError

from apps.audit.services import request_actor
from apps.catalog.models import MenuItem, MenuItemVariant
from apps.core.models import Tenant
from apps.orders.models import Order
from apps.orders.services import (
    add_order_line,
    create_invoice_from_order,
    create_order,
    send_to_kitchen,
)

PAY = "pay"
BILL = "bill"
HOLD = "hold"
BILLING_ACTIONS = (PAY, BILL)


class QuickSaleReplay(Exception):
    """The ``client_uuid`` sale was committed by a concurrent request: answer with it."""

    def __init__(self, order: Order):
        super().__init__("replay")
        self.order = order


class QuickSaleNotFound(Exception):
    """Item or variant not in this shop → 404 ``not_found``."""

    def __init__(self, message: str, details: dict):
        super().__init__(message)
        self.details = details


class TotalChanged(Exception):
    """``expected_total`` ≠ the bill total → 409 ``total_changed``."""

    def __init__(self, total: Decimal, expected_total: Decimal):
        super().__init__(f"Total is now {total} (the screen showed {expected_total}).")
        self.total = total
        self.expected_total = expected_total


class QuickSaleBillingError(ValueError):
    """Payment / close refused by a billing service → 400 ``billing_error``."""


@dataclass
class QuickSaleResult:
    order: Order
    invoice_id: UUID | None
    # ``pay``: close skipped the BILL print per the shop's ``paid_bill_print``
    # (quick-bill.md § Printing when a bill is paid).
    bill_print_skipped: bool = False
    # ``bill``: the pre-bill slip queued for the print app (None: nothing queued — no bill
    # printer, bill printing off). The POS follows it to printed / failed (§ Pre-bill slip).
    pre_bill_job_id: UUID | None = None


def kitchen_in_use(tenant: Tenant) -> bool:
    """Fire the lines when the shop has a kitchen: KOT printing (``print_kot_on_send`` with
    the Printers switch on) or the kitchen screen (plan-modules.md)."""
    kot_prints = bool(getattr(tenant, "print_kot_on_send", False)) and tenant.has_feature(
        "hardware.print"
    )
    return kot_prints or tenant.has_feature("orders.kds")


def find_sale(tenant: Tenant, client_uuid: UUID | None) -> Order | None:
    """The order a ``client_uuid`` already made in this shop (a replay), else ``None``."""
    if not client_uuid:
        return None
    return Order.objects.for_tenant(tenant).filter(client_uuid=client_uuid).first()


def payment_key(*, client_uuid: UUID | None, invoice_id) -> str:
    """Payment idempotency key: one payment per sale, whatever retries the POS does."""
    return f"qs:{client_uuid or invoice_id}"


def _payment_parts(
    data: dict, *, due, invoice_id, key: str | None = None
) -> list[tuple[str, object, str, str]]:
    """``(method, amount, reference, idempotency key)`` per payment: the one ``payment`` for the
    whole due, or the split ``payments`` (the last takes the rest; key ``…:<method>``).
    ``key``: the payment key (default ``payment_key``: ``qs:…``)."""
    from apps.billing.services import split_payment_amounts

    key = key or payment_key(client_uuid=data.get("client_uuid"), invoice_id=invoice_id)
    if data.get("payments"):
        return [
            (method, amount, reference, f"{key}:{method}")
            for method, amount, reference in split_payment_amounts(due, data["payments"])
        ]
    payment = data["payment"]
    return [(payment["method"], due, payment.get("reference") or "", key)]


def _load_catalog(tenant: Tenant, lines: list[dict]) -> tuple[dict, dict]:
    """Items and variants of the cart in two tenant-scoped queries (404 on any miss)."""
    item_ids = {ln["menu_item_id"] for ln in lines}
    items = {i.id: i for i in MenuItem.objects.for_tenant(tenant).filter(pk__in=item_ids)}
    for item_id in (ln["menu_item_id"] for ln in lines):
        if item_id not in items:
            raise QuickSaleNotFound(
                "Menu item not found", {"menu_item_id": str(item_id)}
            )
    variant_ids = {ln["variant_id"] for ln in lines if ln.get("variant_id")}
    variants = {}
    if variant_ids:
        variants = {
            v.id: v
            for v in MenuItemVariant.objects.for_tenant(tenant).filter(pk__in=variant_ids)
        }
        for variant_id in variant_ids:
            if variant_id not in variants:
                raise QuickSaleNotFound(
                    "Menu item variant not found", {"variant_id": str(variant_id)}
                )
    return items, variants


def _create_order(request, *, tenant: Tenant, data: dict) -> Order:
    from apps.core.staff_attribution import acting_staff

    client_uuid = data.get("client_uuid")
    try:
        order = create_order(
            tenant=tenant,
            table=None,
            table_label=data["table_label"],
            client_uuid=client_uuid,
            branch=getattr(request, "branch", None),
            taken_by=acting_staff(request),  # staff-sales.md
            is_parcel=bool(data.get("is_parcel", False)),
            is_quick_bill=True,  # the order's origin (quick-bill.md)
            # takeaway-tokens.md § Parcel contact (cleaned by QuickSaleSerializer).
            parcel_name=data.get("parcel_name") or "",
            parcel_phone=data.get("parcel_phone") or "",
            audit=True,  # order.create (audit.md § New actions)
            actor=request_actor(request),
            request_id=getattr(request, "request_id", "") or "",
        )
    except IntegrityError:
        # Same client_uuid committed by a concurrent request (shop without tokens: no
        # counter lock to wait on). ``create_order`` ran in its own savepoint.
        existing = find_sale(tenant, client_uuid)
        if existing is not None:
            raise QuickSaleReplay(existing)
        raise
    if client_uuid and order.lines.exists():
        # ``create_order`` returned a sale a concurrent request committed while this one
        # waited on the token counter: a fresh order has no lines yet.
        raise QuickSaleReplay(order)
    return order


def pay_and_close(request, *, tenant: Tenant, invoice, data: dict, key: str | None = None):
    """Pay the full due (one method, or split parts) and close, mirroring
    ``POST …/payments/`` + ``POST …/close/``. ``key``: the payment key (default
    ``payment_key``; checkout passes ``checkout:<invoice id>``). Used by the quick sale and
    the open-orders checkout (quick-bill.md § Open orders screen)."""
    from apps.billing.controls import audit_close, audit_payment
    from apps.billing.locking import IdempotencyConflict, InvoiceNotOpen
    from apps.billing.services import close_invoice, invoice_amount_due, record_payment
    from apps.core.staff_attribution import acting_staff
    from apps.printjobs.services import enqueue_drawer_kick_for_payment

    rid = getattr(request, "request_id", None) or ""
    try:
        due = invoice_amount_due(invoice)
        if due > 0:
            for method, amount, reference, part_key in _payment_parts(
                data, due=due, invoice_id=invoice.id, key=key
            ):
                paid = record_payment(
                    tenant=tenant,
                    invoice=invoice,
                    method=method,
                    amount=amount,
                    reference=reference,
                    idempotency_key=part_key,
                    received_by=acting_staff(request),  # staff-sales.md
                )
                if not getattr(paid, "replayed", False):
                    audit_payment(request, invoice, paid)
                    enqueue_drawer_kick_for_payment(request=request, invoice=invoice, payment=paid)
        closed = close_invoice(tenant=tenant, invoice=invoice, request_id=rid)
    except (InvoiceNotOpen, IdempotencyConflict):
        raise
    except ValueError as exc:
        raise QuickSaleBillingError(str(exc)) from exc
    if not getattr(closed, "already_closed", False):
        audit_close(request, closed)
    return closed


def check_expected_total(invoice, expected: Decimal | None) -> None:
    """The total the cashier was shown must still be the bill total → else
    ``TotalChanged`` (409 ``total_changed``; the caller's transaction rolls back)."""
    if expected is not None and invoice.total != expected:
        raise TotalChanged(invoice.total, expected)


def print_pre_bill(*, tenant: Tenant, invoice, order: Order) -> UUID | None:
    """Pre-bill of the open bill to the bill printer (when bill printing is on); the queued
    job's id, None when nothing was queued. The pre-bill marker follows when the print app
    says it printed (quick-bill.md § Printing when a bill is paid)."""
    from apps.printjobs.services import enqueue_pre_bill_if_enabled

    job = enqueue_pre_bill_if_enabled(tenant=tenant, invoice=invoice, order=order)
    return job.id if job is not None else None


def run_quick_sale(request, *, tenant: Tenant, data: dict) -> QuickSaleResult:
    """Make the sale. Call inside ``transaction.atomic()``; see the module docstring.

    Raises ``QuickSaleReplay``, ``QuickSaleNotFound``, ``ItemUnavailableError``,
    ``ModifierSelectionError``, ``TotalChanged``, ``InvoiceNotOpen`` /
    ``IdempotencyConflict``, ``QuickSaleBillingError`` or a plain ``ValueError`` (order
    services: stock, closed order …)."""
    from apps.billing import selectors as billing_selectors

    lines = data["lines"]
    items, variants = _load_catalog(tenant, lines)
    order = _create_order(request, tenant=tenant, data=data)
    for ln in lines:
        add_order_line(
            tenant=tenant,
            order=order,
            menu_item=items[ln["menu_item_id"]],
            quantity=ln["quantity"],
            variant=variants.get(ln.get("variant_id")) if ln.get("variant_id") else None,
            kitchen_note=ln.get("kitchen_note", ""),
            modifier_option_ids=ln.get("modifier_option_ids") or [],
        )

    action = data["action"]
    if action == HOLD:
        return QuickSaleResult(order=order, invoice_id=None)

    if kitchen_in_use(tenant):
        send_to_kitchen(  # KOT when print_kot_on_send; audited order.kot
            tenant=tenant, order=order, audit=True, actor=request_actor(request),
            request_id=getattr(request, "request_id", "") or "",
        )
    order = create_invoice_from_order(
        tenant=tenant, order=order, client_uuid=data.get("client_uuid")
    )
    invoice = billing_selectors.get_invoice(tenant, order.invoice_id)
    discount = data.get("discount")
    pricing_before = None
    if discount:
        from apps.billing.controls import pricing_snapshot
        from apps.billing.services import set_invoice_pricing

        pricing_before = pricing_snapshot(invoice)
        set_invoice_pricing(
            tenant=tenant,
            invoice=invoice,
            discount_type=discount["type"],
            discount_value=discount["value"],
            discount_reason=discount["reason"],
        )
        invoice = billing_selectors.get_invoice(tenant, invoice.id)
    check_expected_total(invoice, data.get("expected_total"))
    if discount:
        from apps.billing.controls import guard_and_audit_pricing

        # After the total check, so a 409 leaves the manager's single-use token unused.
        # Missing / wrong approval → ManagerApprovalRequired (403) rolls the sale back.
        guard_and_audit_pricing(
            request, invoice, pricing_before, approval_object_id=data["client_uuid"]
        )

    if action == BILL:
        # quick-bill.md § Printing when a bill is paid: the guest holds this total.
        # § Leaving an open bill: a pay-later bill stays even when the slip never prints.
        invoice.pay_later = True
        invoice.save(update_fields=["pay_later", "updated_at"])
        job_id = print_pre_bill(tenant=tenant, invoice=invoice, order=order)
        return QuickSaleResult(order=order, invoice_id=invoice.id, pre_bill_job_id=job_id)

    closed = pay_and_close(request, tenant=tenant, invoice=invoice, data=data)
    return QuickSaleResult(
        order=order,
        invoice_id=closed.id,
        bill_print_skipped=bool(getattr(closed, "bill_print_skipped", False)),
    )


# --- add items to a printed bill (quick-bill.md § Add items to a printed bill) ----------


class BillNotOpen(Exception):
    """The order has no open bill (paid, discarded, void) or is closed → 409
    ``bill_not_open``."""

    code = "bill_not_open"
    MESSAGE = (
        "This order has no open bill: it was paid, discarded or cancelled. "
        "Start a new bill for the extra items."
    )

    def __init__(self, order: Order, invoice_status: str | None):
        super().__init__(self.MESSAGE)
        self.details = {"order_status": order.status, "invoice_status": invoice_status}


class SplitBill(Exception):
    """The order's lines sit on 2+ open bills → 409 ``split_bill``."""

    code = "split_bill"

    def __init__(self, invoices: list):
        super().__init__(
            f"This order's items are on {len(invoices)} open bills. Add the items on the ticket."
        )
        self.details = {"invoice_ids": [str(inv.id) for inv in invoices]}


@dataclass
class QuickAddResult:
    order: Order
    invoice_id: UUID
    line_ids: list
    total_before: Decimal
    total_after: Decimal


def run_quick_add(request, *, tenant: Tenant, order: Order, data: dict) -> QuickAddResult:
    """Put new items on the order AND its one open bill. Call inside
    ``transaction.atomic()``: any exception rolls everything back.

    Locks: the order's open bills, then the order (``set_order_parcel`` order: close /
    discard lock the bill first). Lines get the same checks as ``POST /orders/<id>/lines/``;
    a shop with a kitchen fires only these lines (ADD-ON KOT); the bill gets them at the
    order line's snapshot price, modifiers and item adjustment, then is recalculated (packing
    follows its ``packing_applied``). ``print_pre_bill`` queues a pre-bill with the new total
    (marked when the print app says it printed). Raises ``QuickSaleNotFound``, ``BillNotOpen``, ``SplitBill``,
    ``ItemUnavailableError``, ``ModifierSelectionError`` or a plain ``ValueError``."""
    from apps.audit.services import audit_request
    from apps.billing import selectors as billing_selectors
    from apps.billing.services import add_invoice_line
    from apps.orders.services import assert_open_invoices_locked, lock_order_open_invoices

    if order.tenant_id != tenant.id:
        raise ValueError("Order tenant mismatch")
    lines = data["lines"]
    items, variants = _load_catalog(tenant, lines)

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

    new_lines = [
        add_order_line(
            tenant=tenant,
            order=order,
            menu_item=items[ln["menu_item_id"]],
            quantity=ln["quantity"],
            variant=variants.get(ln.get("variant_id")) if ln.get("variant_id") else None,
            kitchen_note=ln.get("kitchen_note", ""),
            modifier_option_ids=ln.get("modifier_option_ids") or [],
        )
        for ln in lines
    ]
    line_ids = [line.id for line in new_lines]
    if kitchen_in_use(tenant):
        send_to_kitchen(  # ADD-ON KOT; audited order.kot
            tenant=tenant, order=order, line_ids=line_ids, audit=True,
            actor=request_actor(request), request_id=getattr(request, "request_id", "") or "",
        )

    for line in new_lines:
        # Bill at the order line's snapshot (orders.md / modifiers.md § Billing), like
        # ``create_invoice_from_order``; stock was checked when the line was added.
        add_invoice_line(
            tenant=tenant,
            invoice=invoice,
            menu_item=line.menu_item,
            quantity=line.quantity,
            variant=line.variant,
            skip_stock_check=True,
            unit_price=line.unit_price,
            modifiers=list(line.modifiers or []),
            discount_type=line.discount_type,
            discount_value=line.discount_value,
            discount_reason=line.discount_reason,
            order_line_id=line.id,
        )
        line.invoice = invoice
        line.save(update_fields=["invoice", "updated_at"])

    invoice = billing_selectors.get_invoice(tenant, invoice.id)  # recalculated total
    if data.get("print_pre_bill", True):
        from apps.printjobs.services import enqueue_pre_bill_if_enabled

        enqueue_pre_bill_if_enabled(tenant=tenant, invoice=invoice, order=order)

    audit_request(
        request,
        action="invoice.add_items",
        object_type="Invoice",
        object_id=str(invoice.id),
        payload={
            "order_id": str(order.id),
            "line_ids": [str(i) for i in line_ids],
            "total_before": str(total_before),
            "total_after": str(invoice.total),
        },
    )
    return QuickAddResult(
        order=order,
        invoice_id=invoice.id,
        line_ids=line_ids,
        total_before=total_before,
        total_after=invoice.total,
    )
