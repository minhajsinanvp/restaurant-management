"""Orders write logic — see docs/v2/types/orders.md."""
from __future__ import annotations

import copy
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from django.db import transaction
from django.db.models import Max, Q
from django.utils import timezone

from apps.billing.line_discounts import (
    LineDiscountType,
    clean_line_discount,
    line_discount_amount,
    line_gross,
)
from apps.billing.services import add_invoice_line, create_invoice
from apps.catalog.models import MenuItem, MenuItemVariant
from apps.core.models import Branch, Tenant, User
from apps.orders.models import KITCHEN_NOTE_MAX, Order, OrderLine
from apps.tables.models import Table
from apps.tables.services import occupy_table, release_order_tables_if_idle


class ItemUnavailableError(ValueError):
    """Item is not available or removed → 400 ``item_unavailable`` (item-availability.md)."""

    def __init__(self, menu_item: MenuItem):
        self.menu_item_id = menu_item.id
        if not menu_item.is_active:
            message = f"{menu_item.name} is no longer on the menu."
        else:
            message = f"{menu_item.name} is not available right now."
        super().__init__(message)


def assert_item_orderable(menu_item: MenuItem) -> None:
    """New adds / qty increases only; lines already on an order stay billable."""
    if not (menu_item.is_active and menu_item.is_available):
        raise ItemUnavailableError(menu_item)


def _next_order_number(tenant: Tenant) -> str:
    """ORD-0001, … ORD-9999, ORD-10000: per-shop counter (running-numbers.md)."""
    from apps.core.running_numbers import next_running_number

    return next_running_number(tenant, "ORD", Order)


def _refresh_order_status_from_lines(order: Order) -> Order:
    """When in kitchen flow, bump order to ready if all non-void lines are ready/served."""
    if order.status in Order.CLOSED_STATUSES or order.status == Order.Status.OPEN:
        return order
    active = order.lines.exclude(status=OrderLine.Status.VOID)
    if not active.exists():
        return order
    if active.filter(status=OrderLine.Status.PENDING).exists():
        return order
    if active.filter(status=OrderLine.Status.PREPARING).exists():
        if order.status != Order.Status.IN_KITCHEN:
            order.status = Order.Status.IN_KITCHEN
            order.save(update_fields=["status", "updated_at"])
        return order
    # all ready or served
    update_fields = ["status", "updated_at"]
    if active.filter(status=OrderLine.Status.READY).exists():
        order.status = Order.Status.READY
    elif active.filter(status=OrderLine.Status.SERVED).count() == active.count():
        order.status = Order.Status.SERVED
        # Every sent dish is served (kitchen screen or the waiter's Served tap): the "food
        # served?" ring of the last send is over (waiter-rings.md § 2).
        last_send = active.aggregate(last=Max("sent_at"))["last"]
        if order.served_at is None or (last_send is not None and order.served_at < last_send):
            order.served_at = timezone.now()
            update_fields.append("served_at")
    else:
        order.status = Order.Status.READY
    order.save(update_fields=update_fields)
    return order


def normalize_kitchen_note(value) -> str:
    """Line kitchen note (kitchen-notes.md § Line note): trim, collapse runs of whitespace
    (incl. newlines / tabs) to one space, cut at ``KITCHEN_NOTE_MAX`` (80) characters."""
    return " ".join(str(value or "").split())[:KITCHEN_NOTE_MAX].rstrip()


def _lock_line_with_order(line: OrderLine) -> OrderLine:
    """Lock the line's order, then the line, and return a fresh line on that order.

    Table moves lock orders before lines (``table_moves.py``); taking the same order here
    means a KDS bump / void / qty change racing a merge waits instead of deadlocking. While
    the order lock is held nothing can move the line off it, so the line's ``order_id`` is
    re-read after locking and followed if a merge moved it just before.
    """
    order_id = line.order_id
    for _ in range(3):
        order = Order.objects.select_for_update().get(pk=order_id)
        current = OrderLine.objects.only("order_id").get(pk=line.pk).order_id
        if current == order.id:
            fresh = OrderLine.objects.select_for_update().get(pk=line.pk)
            fresh.order = order
            return fresh
        order_id = current
    raise ValueError("This item was just moved to another ticket. Refresh and try again.")


@transaction.atomic
def create_order(
    *,
    tenant: Tenant,
    table_label: str = "",
    table: Table | None = None,
    notes: str = "",
    client_uuid: UUID | None = None,
    branch: Branch | None = None,
    taken_by: User | None = None,
    is_parcel: bool | None = None,
    is_quick_bill: bool = False,
    parcel_name: str = "",
    parcel_phone: str = "",
    audit: bool = False,
    actor: User | None = None,
    request_id: str = "",
) -> Order:
    """``parcel_name`` / ``parcel_phone`` (takeaway-tokens.md § Parcel contact): already
    cleaned by the body serializer; saved on a new order only.
    ``taken_by`` (staff-sales.md): who took the order. A ``client_uuid`` replay returns
    the existing order unchanged, so a replay never changes who is recorded.
    ``is_parcel`` (packing-charge.md): ``None`` = the default (takeaway is a parcel, dine-in
    is not); the counter quick sale passes the cashier's choice (quick-bill.md).
    ``is_quick_bill``: the order comes from the counter quick sale (quick-bill.md).
    ``audit``: write ``order.create`` (audit.md § New actions) for a NEW order only — POS and
    quick sale pass it; a replay returns the existing order with no row, and a table-move
    split (``table_moves``) never logs one. Same transaction as the order."""
    from apps.core.branch_services import ensure_default_branch
    from apps.core.staff_attribution import staff_for_tenant

    taken_by = staff_for_tenant(tenant, taken_by)
    if client_uuid:
        existing = Order.objects.for_tenant(tenant).filter(client_uuid=client_uuid).first()
        if existing:
            return existing
    if table is not None:
        if table.tenant_id != tenant.id:
            raise ValueError("Table tenant mismatch")
        from apps.core.module_gates import TABLES, require_module

        require_module(tenant, TABLES)  # 403 feature_disabled (plan-modules.md)
        if table.status == Table.Status.BLOCKED:
            raise ValueError("Table is blocked")
        # Q6: one open ticket per table. Lock the table row so two taps at the same moment
        # can't both open one; the second gets this message (was: a hidden second bill).
        from apps.tables.services import current_order_for_table

        Table.objects.select_for_update().only("id").get(pk=table.pk)
        busy = current_order_for_table(tenant, table)
        if busy is not None:
            raise ValueError(
                f"{table.code} already has an open ticket ({busy.number}). Open that ticket."
            )
        occupy_table(tenant=tenant, table=table)
        table_label = table.code
    elif not (table_label or "").strip():
        table_label = "Takeaway"
    branch = branch or (table.branch if table else None) or ensure_default_branch(
        tenant=tenant
    )
    token = None
    if table is None and getattr(tenant, "tokens_enabled", False):
        # takeaway-tokens.md: lock the branch's counter for today's business date first,
        # so takeaway creates on this branch run one at a time (the number below is then
        # computed after any concurrent create committed).
        from apps.orders import tokens

        seq = tokens.lock_token_sequence(
            tenant=tenant,
            branch=branch,
            business_date=tokens.token_business_date(tenant, timezone.now()),
        )
        if client_uuid:
            # A concurrent replay of the same ticket may have committed while we waited.
            existing = Order.objects.for_tenant(tenant).filter(client_uuid=client_uuid).first()
            if existing:
                return existing
        token = tokens.take_token(seq, token_max=int(tenant.token_max or 0))
    order = Order.objects.create(
        tenant=tenant,
        branch=branch,
        number=_next_order_number(tenant),
        table=table,
        table_label=table_label.strip(),
        notes=notes or "",
        client_uuid=client_uuid,
        status=Order.Status.OPEN,
        # packing-charge.md: takeaway (no table) is a parcel by default; dine-in is not.
        is_parcel=(table is None) if is_parcel is None else bool(is_parcel),
        token_number=token.number if token else None,
        token_business_date=token.business_date if token else None,
        taken_by=taken_by,
        is_quick_bill=bool(is_quick_bill),
        parcel_name=parcel_name or "",
        parcel_phone=parcel_phone or "",
    )
    if audit:
        from apps.audit.services import record_audit

        record_audit(
            action="order.create",
            tenant=tenant,
            actor=actor,
            object_type="Order",
            object_id=str(order.id),
            request_id=request_id or "",
            payload={
                "number": order.number,
                "table": order.table_label if order.table_id else "",
                "parcel": bool(order.is_parcel),
                "quick_bill": bool(order.is_quick_bill),
            },
        )
    return order


@transaction.atomic
def add_order_line(
    *,
    tenant: Tenant,
    order: Order,
    menu_item: MenuItem,
    quantity: Decimal = Decimal("1"),
    variant: MenuItemVariant | None = None,
    kitchen_note: str = "",
    seat: str = "",
    modifier_option_ids: list | None = None,
) -> OrderLine:
    """Add a pending line. ``modifier_option_ids`` are validated against the item's
    modifier groups (``ModifierSelectionError``, a ``ValueError``); the line stores the
    snapshot in ``modifiers`` and ``unit_price`` = variant/base + Σ option price."""
    from apps.catalog.modifier_services import resolve_line_modifiers

    if order.tenant_id != tenant.id:
        raise ValueError("Order tenant mismatch")
    # Status under a row lock: a concurrent merge / move (table-moves.md) must not leave a
    # new line on an order that just closed.
    order.status = Order.objects.select_for_update().only("status").get(pk=order.pk).status
    if order.status in Order.CLOSED_STATUSES:
        raise ValueError("Cannot add lines to this order")
    if menu_item.tenant_id != tenant.id:
        raise ValueError("Menu item tenant mismatch")
    assert_item_orderable(menu_item)
    if variant and variant.item_id != menu_item.id:
        raise ValueError("Variant does not belong to menu item")

    modifiers, modifiers_total = resolve_line_modifiers(
        tenant=tenant, menu_item=menu_item, option_ids=modifier_option_ids
    )

    if variant:
        unit_price = variant.price
        name = f"{menu_item.name} ({variant.name})"
    else:
        unit_price = menu_item.base_price
        name = menu_item.name
    # name_snapshot stays the item (+ variant) name; modifiers are never folded into it.
    unit_price = unit_price + modifiers_total

    line = OrderLine.objects.create(
        tenant=tenant,
        order=order,
        menu_item=menu_item,
        variant=variant,
        name_snapshot=name,
        quantity=quantity,
        unit_price=unit_price,
        modifiers=modifiers,
        kitchen_note=normalize_kitchen_note(kitchen_note),
        seat=(seat or "").strip()[:32],
        status=OrderLine.Status.PENDING,
    )
    if order.status in (
        Order.Status.READY,
        Order.Status.SERVED,
    ):
        # New items after ready → back to kitchen pipeline
        order.status = Order.Status.IN_KITCHEN
        order.save(update_fields=["status", "updated_at"])
    return line


@transaction.atomic
def send_to_kitchen(
    *,
    tenant: Tenant,
    order: Order,
    line_ids: list | None = None,
    audit: bool = False,
    actor: User | None = None,
    request_id: str = "",
) -> Order:
    """Fire pending lines to kitchen (first send or fire-new).

    Pending lines become preparing so a later fire-new only sends new adds. ``line_ids``:
    fire only those pending lines (quick-add, quick-bill.md § Add items to a printed bill).
    Every line fired here gets the same ``sent_at`` (one "send", service-speed.md § 1) —
    Send kitchen, quick sale, quick-add, checkout and their offline replays all come here.
    ``audit``: write ``order.kot`` for this send (audit.md § New actions); every caller from
    a request passes it with the request's ``actor`` / ``request_id``.
    """
    if order.tenant_id != tenant.id:
        raise ValueError("Order tenant mismatch")
    order.status = Order.objects.select_for_update().only("status").get(pk=order.pk).status
    if order.status in Order.CLOSED_STATUSES:
        raise ValueError("Cannot send a closed order to kitchen")
    pending_qs = order.lines.filter(status=OrderLine.Status.PENDING)
    if line_ids is not None:
        pending_qs = pending_qs.filter(id__in=list(line_ids))
    pending = list(pending_qs.select_related("menu_item", "variant"))
    if not pending:
        raise ValueError("No pending lines to send")
    # ``order.kot`` add-on: lines of this order went to the kitchen before this send.
    add_on = audit and (
        order.lines.exclude(pk__in=[line.id for line in pending])
        .filter(
            Q(sent_at__isnull=False)
            | Q(status__in=(OrderLine.Status.PREPARING, OrderLine.Status.READY, OrderLine.Status.SERVED))
        )
        .exists()
    )
    sent_at = timezone.now()
    for line in pending:
        line.status = OrderLine.Status.PREPARING
        line.sent_at = sent_at
        line.save(update_fields=["status", "sent_at", "updated_at"])
    order.status = Order.Status.IN_KITCHEN
    # A new send starts a new "food served?" / parcel ring: an old snooze must not hold it.
    order.ring_quiet_until = None
    order.save(update_fields=["status", "ring_quiet_until", "updated_at"])
    if audit:
        from apps.audit.services import record_audit

        record_audit(
            action="order.kot",
            tenant=tenant,
            actor=actor,
            object_type="Order",
            object_id=str(order.id),
            request_id=request_id or "",
            payload={
                "order_id": str(order.id),
                "number": order.number,
                "table": order.table_label if order.table_id else "",
                "add_on": bool(add_on),
                "lines": [{"name": line.name_snapshot, "quantity": str(line.quantity)} for line in pending],
            },
        )
    from apps.printjobs.services import enqueue_kot_if_enabled

    enqueue_kot_if_enabled(tenant=tenant, order=order, lines=pending)
    return order


def line_needs_void_approval(line: OrderLine) -> bool:
    """Voiding a line already fired to the kitchen needs a manager (manager-approval.md)."""
    return line.status not in (OrderLine.Status.PENDING, OrderLine.Status.VOID)


def order_needs_cancel_approval(order: Order) -> bool:
    """Cancelling an order with any fired (non-pending, non-void) line needs a manager."""
    return order.lines.exclude(
        status__in=[OrderLine.Status.PENDING, OrderLine.Status.VOID]
    ).exists()


@transaction.atomic
def cancel_order(
    *,
    tenant: Tenant,
    order: Order,
    reason: str = "",
    actor=None,
    approved_by=None,
    request_id: str = "",
) -> Order:
    if order.tenant_id != tenant.id:
        raise ValueError("Order tenant mismatch")
    if order.status == Order.Status.BILLED:
        raise ValueError("Cannot cancel a billed order")
    if order.status == Order.Status.MERGED:
        raise ValueError("Cannot cancel a merged order")
    if order.status == Order.Status.CANCELLED:
        return order
    if order.invoice_id:
        raise ValueError("Cannot cancel order linked to an invoice")
    reason = (reason or "").strip()[:255]
    active = list(
        order.lines.exclude(status=OrderLine.Status.VOID).values_list(
            "name_snapshot", "quantity", "status"
        )
    )
    fired_lines = list(  # kitchen already has these → CANCEL KOT (print-jobs.md)
        order.lines.filter(
            status__in=[OrderLine.Status.PREPARING, OrderLine.Status.READY, OrderLine.Status.SERVED]
        )
    )
    order.status = Order.Status.CANCELLED
    order.save(update_fields=["status", "updated_at"])
    # Free soft-reserved stock: void active lines so they no longer reserve
    order.lines.exclude(status=OrderLine.Status.VOID).update(
        status=OrderLine.Status.VOID, void_reason=reason or "Order cancelled"
    )
    from apps.printjobs.services import enqueue_cancel_kot_if_fired

    enqueue_cancel_kot_if_fired(
        tenant=tenant, order=order, lines=fired_lines, reason=reason or "Order cancelled"
    )
    release_order_tables_if_idle(tenant=tenant, order=order)

    from apps.audit.services import record_audit

    record_audit(
        action="order.cancel",
        tenant=tenant,
        actor=actor,
        object_type="Order",
        object_id=str(order.id),
        request_id=request_id or "",
        payload={
            "number": order.number,
            "reason": reason,
            "approved_by": str(approved_by.id) if approved_by else "",
            "lines": [
                {"name": n, "quantity": str(q), "status": st} for n, q, st in active
            ],
        },
    )
    return order


# Kitchen flow order (kds.md "Forward-only bumps"). VOID is not a bump target.
KITCHEN_FLOW: tuple[str, ...] = (
    OrderLine.Status.PENDING,
    OrderLine.Status.PREPARING,
    OrderLine.Status.READY,
    OrderLine.Status.SERVED,
)


def _can_recall(actor) -> bool:
    """Owner/manager may undo one kitchen bump (mis-tap). Kitchen/floor staff may not."""
    from apps.core.roles import MANAGERS

    return bool(actor is not None and getattr(actor, "role", None) in MANAGERS)


def _kitchen_time_changes(line: OrderLine, current: str, status: str) -> list[str]:
    """Service-speed times for a ``current → status`` move (service-speed.md § 1); returns
    the changed field names.

    - Leaving ``pending`` here (a screen bumping a line nobody sent) is that line's own send.
    - The first ``ready`` — or ``served`` when bumped straight there — sets ``ready_at``; it
      is never moved later (ready → served keeps it).
    - A recall back to ``preparing`` clears ``ready_at``; the next Ready sets it again. A
      served → ready recall keeps it (the dish was ready then).
    """
    now = timezone.now()
    changed: list[str] = []
    if current == OrderLine.Status.PENDING and line.sent_at is None:
        line.sent_at = now
        changed.append("sent_at")
    if status in (OrderLine.Status.READY, OrderLine.Status.SERVED):
        if line.ready_at is None:
            line.ready_at = now
            changed.append("ready_at")
    elif status == OrderLine.Status.PREPARING and line.ready_at is not None:
        line.ready_at = None
        changed.append("ready_at")
    return changed


@transaction.atomic
def set_line_status(
    *,
    tenant: Tenant,
    line: OrderLine,
    status: str,
    actor=None,
    request_id: str = "",
) -> OrderLine:
    """Move a line along ``pending → preparing → ready → served``.

    Forward moves (any number of steps) are allowed for every KDS role. Re-sending the
    current status is a no-op (double taps, retries). Backward moves are refused, except
    that an owner/manager ``actor`` may recall exactly one step from ``ready``/``served``
    (never back to ``pending``, which would re-fire the KOT); recalls are audited.
    ``actor=None`` (internal callers) gets the strict forward-only rule.
    """
    if line.tenant_id != tenant.id:
        raise ValueError("Line tenant mismatch")
    if status == OrderLine.Status.VOID:
        raise ValueError("Use void endpoint with a reason")
    if status not in OrderLine.Status.values:
        raise ValueError("Invalid line status")
    # Read the current status under a row lock: two kitchen screens bumping the same
    # line must not let a stale screen move it backwards.
    line = _lock_line_with_order(line)
    # A billed (paid) order stays on the KDS until its lines are served — pay-first
    # cafés close the bill before the food is ready (kds.md).
    if line.order.status in (Order.Status.CANCELLED, Order.Status.MERGED):
        raise ValueError(f"Order is {line.order.status}")
    current = line.status
    if current == OrderLine.Status.VOID:
        raise ValueError("Line is void")
    if status == current:
        return line
    was, to = KITCHEN_FLOW.index(current), KITCHEN_FLOW.index(status)
    recall = to < was
    if recall:
        one_step = was - to == 1 and status != OrderLine.Status.PENDING
        if not (one_step and _can_recall(actor)):
            raise ValueError(
                f"Kitchen bumps are forward-only (line is {current}); "
                "a manager can recall one step"
                if one_step
                else f"Cannot move a {current} line back to {status}"
            )
    line.status = status
    update_fields = ["status", "updated_at", *_kitchen_time_changes(line, current, status)]
    line.save(update_fields=update_fields)
    _refresh_order_status_from_lines(line.order)
    if recall:
        from apps.audit.services import record_audit

        record_audit(
            action="order.line.recall",
            tenant=tenant,
            actor=actor,
            object_type="OrderLine",
            object_id=str(line.id),
            request_id=request_id or "",
            payload={
                "order_id": str(line.order_id),
                "name": line.name_snapshot,
                "from": current,
                "to": status,
            },
        )
    return line


@transaction.atomic
def void_order_line(
    *,
    tenant: Tenant,
    line: OrderLine,
    reason: str,
    actor=None,
    request_id: str = "",
    approved_by=None,
) -> OrderLine:
    if line.tenant_id != tenant.id:
        raise ValueError("Line tenant mismatch")
    line = _lock_line_with_order(line)
    if line.order.status in Order.CLOSED_STATUSES:
        raise ValueError("Cannot void lines on a closed order")
    was_status = line.status
    if line.status == OrderLine.Status.VOID:
        raise ValueError("Line already void")
    if line.invoice_id:
        raise ValueError("Cannot void a billed line — discard open bill first")
    reason = (reason or "").strip()
    if len(reason) < 3:
        raise ValueError("void reason required (min 3 characters)")

    line.status = OrderLine.Status.VOID
    line.void_reason = reason[:255]
    line.save(update_fields=["status", "void_reason", "updated_at"])
    _refresh_order_status_from_lines(line.order)
    from apps.printjobs.services import enqueue_cancel_kot_if_fired

    enqueue_cancel_kot_if_fired(
        tenant=tenant,
        order=line.order,
        lines=[line],
        was_status={line.id: was_status},
        reason=line.void_reason,
    )

    from apps.audit.services import record_audit

    record_audit(
        action="order.line.void",
        tenant=tenant,
        actor=actor,
        object_type="OrderLine",
        object_id=str(line.id),
        request_id=request_id or "",
        payload={
            "order_id": str(line.order_id),
            "name": line.name_snapshot,
            "quantity": str(line.quantity),
            "reason": line.void_reason,
            "seat": line.seat or "",
            "was_status": was_status,
            "approved_by": str(approved_by.id) if approved_by else "",
        },
    )
    return line


@transaction.atomic
def set_line_seat(*, tenant: Tenant, line: OrderLine, seat: str) -> OrderLine:
    if line.tenant_id != tenant.id:
        raise ValueError("Line tenant mismatch")
    if line.order.status in Order.CLOSED_STATUSES:
        raise ValueError("Order is closed")
    if line.invoice_id:
        raise ValueError("Cannot change seat on a billed line")
    line.seat = (seat or "").strip()[:32]
    line.save(update_fields=["seat", "updated_at"])
    return line


#: Contract message (kitchen-notes.md): the kitchen already has the KOT with the old note.
LINE_NOTE_FIRED_MSG = "Already sent to the kitchen — tell the kitchen or void and re-add."


@transaction.atomic
def set_line_kitchen_note(*, tenant: Tenant, line: OrderLine, kitchen_note: str) -> OrderLine:
    """Edit the kitchen note of a **pending** line (not yet sent). Fired, void and
    closed-order lines are refused. Not audited: no money and no kitchen effect yet
    (the KOT prints when the line is sent)."""
    if line.tenant_id != tenant.id:
        raise ValueError("Line tenant mismatch")
    note = normalize_kitchen_note(kitchen_note)
    line = _lock_line_with_order(line)
    order = line.order
    if order.status in Order.CLOSED_STATUSES:
        raise ValueError(
            f"{order.number} is {order.get_status_display().lower()} — "
            "the note can't be changed."
        )
    if line.status == OrderLine.Status.VOID:
        raise ValueError("This item is void.")
    if line.status != OrderLine.Status.PENDING:
        raise ValueError(LINE_NOTE_FIRED_MSG)
    if line.kitchen_note != note:
        line.kitchen_note = note
        line.save(update_fields=["kitchen_note", "updated_at"])
    return line


@transaction.atomic
def line_qty_change_needs_approval(line: OrderLine, quantity: Decimal) -> bool:
    """
    Lowering qty on a line already fired to the kitchen is a partial void: it needs
    ``Approval.VOID_LINE`` + a reason (manager-approval.md). Increases and pending-line
    changes are free.
    """
    return Decimal(str(quantity)) < line.quantity and line_needs_void_approval(line)


@transaction.atomic
def set_line_quantity(
    *,
    tenant: Tenant,
    line: OrderLine,
    quantity: Decimal,
    reason: str = "",
    actor=None,
    approved_by=None,
    request_id: str = "",
) -> OrderLine:
    """Change qty on an unbilled active line (POS +/-). Fired-line decreases: see above."""
    if line.tenant_id != tenant.id:
        raise ValueError("Line tenant mismatch")
    line = _lock_line_with_order(line)
    if line.order.status in Order.CLOSED_STATUSES:
        raise ValueError("Order is closed")
    if line.status == OrderLine.Status.VOID:
        raise ValueError("Cannot change qty on a voided line")
    if line.invoice_id:
        raise ValueError("Cannot change qty on a billed line")
    qty = Decimal(str(quantity))
    if qty <= 0:
        raise ValueError("quantity must be > 0")
    if qty == line.quantity:
        return line
    if qty > line.quantity:
        assert_item_orderable(line.menu_item)

    needs_approval = line_qty_change_needs_approval(line, qty)
    reason = (reason or "").strip()
    if needs_approval:
        if len(reason) < 3:
            raise ValueError("reason required (min 3 characters) to reduce a fired line")
        if approved_by is None:
            raise ValueError("Manager approval required to reduce a fired line")

    before_qty = line.quantity
    line.quantity = qty
    # Item adjustment follows qty (line-discounts.md): percent / nc scale with the line,
    # fixed keeps its money amount but is capped at the new line value.
    line.discount_amount = line_discount_amount(
        line.discount_type, line.discount_value, line_gross(qty, line.unit_price)
    )
    line.save(update_fields=["quantity", "discount_amount", "updated_at"])

    if needs_approval:
        from apps.audit.services import record_audit

        record_audit(
            action="order.line.quantity_decrease",
            tenant=tenant,
            actor=actor,
            object_type="OrderLine",
            object_id=str(line.id),
            request_id=request_id or "",
            payload={
                "order_id": str(line.order_id),
                "name": line.name_snapshot,
                "before_quantity": str(before_qty),
                "after_quantity": str(qty),
                "voided_quantity": str(before_qty - qty),
                "reason": reason[:255],
                "status": line.status,
                "approved_by": str(approved_by.id),
            },
        )
    _print_quantity_change(
        tenant=tenant, line=line, before_qty=before_qty, reason=reason or "Quantity reduced"
    )
    return line


def _print_quantity_change(*, tenant: Tenant, line: OrderLine, before_qty: Decimal, reason: str) -> None:
    """Kitchen slip for − / + on a line the kitchen already has (print-jobs.md § Quantity
    change): ADD-ON with only the extra plates, CANCEL with only the plates taken off.
    A pending line prints nothing here: its KOT prints with the full quantity on send."""
    from apps.printjobs.services import enqueue_cancel_kot_if_fired, enqueue_kot_if_enabled

    if line.status in (OrderLine.Status.PENDING, OrderLine.Status.VOID):
        return
    slip = copy.copy(line)  # never saved
    if line.quantity > before_qty:
        slip.quantity = line.quantity - before_qty
        slip.kept_quantity = before_qty  # a full-order supplier slip lists these too
        enqueue_kot_if_enabled(tenant=tenant, order=line.order, lines=[slip], kot_type="addon")
    else:
        slip.quantity = before_qty - line.quantity
        enqueue_cancel_kot_if_fired(tenant=tenant, order=line.order, lines=[slip], reason=reason)


# --- item adjustments (line-discounts.md) ---------------------------------------------

_DISCOUNT_FIELDS = ("discount_type", "discount_value", "discount_reason", "discount_amount")


def line_discount_snapshot(line: OrderLine) -> dict:
    return {
        "type": line.discount_type,
        "value": str(Decimal(line.discount_value or 0).quantize(Decimal("0.01"))),
        "amount": str(Decimal(line.discount_amount or 0).quantize(Decimal("0.01"))),
        "reason": line.discount_reason or "",
    }


@dataclass
class LineDiscountChange:
    """Result of ``set_line_discount``: the locked line, its open invoice (if any) and the
    before / after snapshots the view uses for approval + audit."""

    line: OrderLine
    invoice: object
    before: dict
    after: dict

    @property
    def changed(self) -> bool:
        return self.before != self.after


_REFRESH_MSG = "This item's bill just changed. Refresh and try again."


def _lock_line_invoice(tenant: Tenant, line: OrderLine):
    """Lock the open bill a line sits on (if any) BEFORE the order / line locks — close and
    discard lock the invoice first, so this order cannot deadlock with them. Returns the
    locked invoice (any status) or None. The line's ``invoice_id`` is re-read under the
    invoice lock; a discard that unlinked it meanwhile is followed."""
    from apps.billing.locking import lock_invoice

    lines = OrderLine.objects.for_tenant(tenant).filter(pk=line.pk)
    for _ in range(3):
        invoice_id = lines.values_list("invoice_id", flat=True).first()
        if invoice_id is None:
            return None
        invoice = lock_invoice(tenant, invoice_id)
        if lines.values_list("invoice_id", flat=True).first() == invoice_id:
            return invoice
    raise ValueError(_REFRESH_MSG)


@transaction.atomic
def set_line_discount(
    *,
    tenant: Tenant,
    line: OrderLine,
    discount_type: str,
    discount_value=None,
    reason: str = "",
) -> LineDiscountChange:
    """Set / change / remove an item adjustment (``percent`` / ``fixed`` / ``nc`` / ``none``).

    Validation (``LineDiscountError``) runs first. The line must be non-void, its order
    active, and not on a closed bill (``InvoiceNotOpen`` → 409). On an open bill the invoice
    line is mirrored and the bill re-priced in this transaction (refused below the amount
    paid). Manager approval + audit are the caller's job (``guard_and_audit_line_discount``),
    inside the same transaction so a missing approval rolls everything back.
    """
    from apps.billing.locking import assert_open
    from apps.billing.services import apply_order_line_discount_to_invoice

    if line.tenant_id != tenant.id:
        raise ValueError("Line tenant mismatch")
    kind, value, reason = clean_line_discount(discount_type, discount_value, reason)
    invoice = _lock_line_invoice(tenant, line)
    if invoice is not None:
        assert_open(invoice)  # closed bill → 409 invoice_closed (credit note instead)
    line = _lock_line_with_order(line)
    if line.invoice_id != (invoice.id if invoice is not None else None):
        raise ValueError(_REFRESH_MSG)
    if line.status == OrderLine.Status.VOID:
        raise ValueError("This item is void.")
    if line.order.status not in Order.ACTIVE_STATUSES:
        raise ValueError(
            f"{line.order.number} is {line.order.get_status_display().lower()} — "
            "items can't be discounted."
        )
    before = line_discount_snapshot(line)
    line.discount_type = kind
    line.discount_value = value
    line.discount_reason = reason
    line.discount_amount = line_discount_amount(kind, value, line_gross(line.quantity, line.unit_price))
    after = line_discount_snapshot(line)
    if before == after:
        return LineDiscountChange(line, invoice, before, after)
    line.save(update_fields=[*_DISCOUNT_FIELDS, "updated_at"])
    if invoice is not None:
        invoice = apply_order_line_discount_to_invoice(tenant=tenant, invoice=invoice, order_line=line)
    return LineDiscountChange(line, invoice, before, after)


def guard_and_audit_line_discount(request, change: LineDiscountChange) -> None:
    """Approval + audit for an item adjustment. Call inside the ``set_line_discount``
    transaction: raising ``ManagerApprovalRequired`` rolls the change back.

    Turning an adjustment on, switching kind or raising the value needs
    ``Approval.NO_CHARGE`` (nc) / ``Approval.DISCOUNT`` (percent: amount_unit percent; fixed:
    money) bound to the line; removing, lowering and reason-only edits are free. Owners /
    managers self-approve. Every change is audited ``order.line.discount``.
    """
    from apps.audit.services import record_audit
    from apps.billing.line_discounts import amount_unit, approval_action
    from apps.core.approvals import Approval, consume_manager_approval

    if not change.changed:
        return
    line = change.line
    action = approval_action(
        change.before["type"], change.before["value"], change.after["type"], change.after["value"]
    )
    approver = None
    if action == Approval.NO_CHARGE:
        approver = consume_manager_approval(request, action, object_id=line.id)
    elif action == Approval.DISCOUNT:
        approver = consume_manager_approval(
            request,
            action,
            object_id=line.id,
            amount=line.discount_value,
            amount_unit=amount_unit(line.discount_type),
        )
    user = getattr(request, "user", None)
    record_audit(
        action="order.line.discount",
        tenant=line.tenant,
        actor=user if user is not None and user.is_authenticated else None,
        object_type="OrderLine",
        object_id=str(line.id),
        request_id=getattr(request, "request_id", "") or "",
        payload={
            "order_id": str(line.order_id),
            "invoice_id": str(line.invoice_id) if line.invoice_id else "",
            "name": line.name_snapshot,
            "quantity": str(line.quantity.normalize()),
            "before": {k: change.before[k] for k in ("type", "value", "amount")},
            "after": {k: change.after[k] for k in ("type", "value", "amount")},
            "reason": change.after["reason"] or change.before["reason"],
            "approved_by": str(approver.id) if approver else "",
        },
    )


def apply_no_charge_to_order_lines(*, tenant: Tenant, invoice_id, reason: str) -> int:
    """Whole-bill no charge (billing ``set_invoice_no_charge``): every non-void order line
    on that bill → ``nc`` with the same reason, so a discard + re-bill keeps it. The caller
    already holds the invoice lock (lock order invoice → lines)."""
    lines = list(
        OrderLine.objects.for_tenant(tenant)
        .select_for_update()
        .filter(invoice_id=invoice_id)
        .exclude(status=OrderLine.Status.VOID)
        .order_by("id")
    )
    now = timezone.now()  # bulk_update skips auto_now
    for line in lines:
        line.discount_type = LineDiscountType.NC
        line.discount_value = Decimal("100")
        line.discount_reason = reason
        line.discount_amount = line_gross(line.quantity, line.unit_price)
        line.updated_at = now
    if lines:
        OrderLine.objects.bulk_update(lines, [*_DISCOUNT_FIELDS, "updated_at"])
    return len(lines)


@transaction.atomic
def create_invoice_from_order(
    *,
    tenant: Tenant,
    order: Order,
    tax_rate: Decimal | None = None,
    line_ids: list | None = None,
    seat: str | None = None,
    filter_by_seat: bool = False,
    client_uuid: UUID | None = None,
) -> Order:
    """Create invoice from unbilled lines. Partial bill when line_ids/seat given.

    The order row is locked (``select_for_update``) and every check — status,
    ``client_uuid`` replay, unbilled lines — runs inside the lock, so two concurrent
    bill calls can never put the same lines on two invoices.
    """
    if order.tenant_id != tenant.id:
        raise ValueError("Order tenant mismatch")
    order = Order.objects.select_for_update().get(pk=order.pk, tenant=tenant)
    if order.status == Order.Status.CANCELLED:
        raise ValueError("Cannot bill cancelled order")
    if order.status == Order.Status.BILLED:
        raise ValueError("Order already fully billed")
    if order.status == Order.Status.MERGED:
        raise ValueError("Order was merged into another ticket — bill that one")

    if client_uuid:
        from apps.billing.models import Invoice

        existing = (
            Invoice.objects.for_tenant(tenant).filter(client_uuid=client_uuid).first()
        )
        if existing:
            # Idempotent offline replay — do not re-add lines
            if order.invoice_id != existing.id:
                order.invoice = existing
                order.save(update_fields=["invoice", "updated_at"])
            return order

    qs = order.lines.exclude(status=OrderLine.Status.VOID).filter(invoice__isnull=True)
    if line_ids is not None:
        ids = list(line_ids)
        if not ids:
            raise ValueError("line_ids empty")
        qs = qs.filter(id__in=ids)
        if qs.count() != len(set(ids)):
            raise ValueError("Some lines missing, void, or already billed")
    if filter_by_seat:
        qs = qs.filter(seat=(seat or "").strip()[:32])

    lines = list(
        qs.select_related("menu_item", "menu_item__tax_profile", "variant").order_by(
            "created_at", "id"
        )
    )
    if not lines:
        raise ValueError("No billable lines for selection")

    invoice = create_invoice(
        tenant=tenant, client_uuid=client_uuid, **order_bill_fields(tenant=tenant, order=order)
    )
    for line in lines:
        add_invoice_line(
            tenant=tenant,
            invoice=invoice,
            tax_rate=tax_rate,
            skip_stock_check=True,
            **order_line_bill_fields(line),
        )
        line.invoice = invoice
        line.save(update_fields=["invoice", "updated_at"])

    order.invoice = invoice
    order.save(update_fields=["invoice", "updated_at"])
    # Table stays occupied until invoices are closed — see try_finalize_order_after_invoice_close
    return order


def order_bill_fields(*, tenant: Tenant, order: Order) -> dict:
    """The bill header a bill from ``order`` gets (``create_invoice`` / ``new_invoice``
    arguments). Shared by ``create_invoice_from_order`` and the open-orders bill preview
    (quick-bill.md § Open orders screen)."""
    from apps.billing.packing import packing_applies

    return {
        "notes": f"From order {order.number}",
        "branch": order.branch,
        # staff-sales.md: the sale belongs to whoever took the order (snapshot).
        "taken_by": order.taken_by,
        # packing-charge.md: parcel order + shop setting on → each line charges packing.
        "packing_applied": packing_applies(is_parcel=order.is_parcel, tenant=tenant),
    }


def order_line_bill_fields(line: OrderLine) -> dict:
    """The bill line an order line becomes (``add_invoice_line`` / ``new_invoice_line``
    arguments): billed at the line's snapshot price (incl. modifiers), never re-read from
    the catalog (orders.md / modifiers.md § Billing); the item adjustment travels with it
    (line-discounts.md). Shared by ``create_invoice_from_order`` and the bill preview."""
    return {
        "menu_item": line.menu_item,
        "quantity": line.quantity,
        "variant": line.variant,
        "unit_price": line.unit_price,
        "modifiers": list(line.modifiers or []),
        "discount_type": line.discount_type,
        "discount_value": line.discount_value,
        "discount_reason": line.discount_reason,
        "order_line_id": line.id,
    }


# --- parcel / packing charge (packing-charge.md) -----------------------------------------

def _open_invoice_ids(tenant: Tenant, order_id) -> set:
    """Open bills holding this order's lines (split bills: several) or linked as its
    ``invoice``. Read without locks; callers lock then re-check."""
    from apps.billing.models import Invoice

    open_status = Invoice.Status.OPEN
    ids = set(
        OrderLine.objects.for_tenant(tenant)
        .filter(order_id=order_id, invoice__status=open_status)
        .order_by()
        .values_list("invoice_id", flat=True)
        .distinct()
    )
    ids.update(
        Order.objects.for_tenant(tenant)
        .filter(pk=order_id, invoice__status=open_status)
        .values_list("invoice_id", flat=True)
    )
    return ids


def lock_order_open_invoices(tenant: Tenant, order_id) -> dict:
    """Lock the order's open bills (id order) BEFORE the order row — close / discard / item
    discounts lock the invoice first, so this order cannot deadlock with them. Returns
    ``{invoice_id: locked Invoice}``; follow with ``assert_open_invoices_locked`` once the
    order row is locked. Caller must be inside ``transaction.atomic``."""
    from apps.billing.locking import lock_invoice

    locked: dict = {}
    for _ in range(3):
        ids = _open_invoice_ids(tenant, order_id)
        missing = sorted(ids - set(locked), key=str)
        if not missing:
            return locked
        for invoice_id in missing:
            locked[invoice_id] = lock_invoice(tenant, invoice_id)
    raise ValueError(_REFRESH_MSG)


def assert_open_invoices_locked(tenant: Tenant, order: Order, locked: dict) -> list:
    """With the order row locked: the open bills that must follow it, all already locked
    (a bill made / discarded meanwhile → refresh error). Returns them, oldest first."""
    ids = _open_invoice_ids(tenant, order.id)
    if not ids <= set(locked):
        raise ValueError(_REFRESH_MSG)
    invoices = [locked[i] for i in ids]
    return sorted(invoices, key=lambda inv: (inv.created_at, str(inv.id)))


def apply_parcel_flag(*, tenant: Tenant, order: Order, is_parcel: bool, invoices: list) -> list:
    """Set ``order.is_parcel`` (order row locked) and make each locked OPEN bill follow:
    ``packing_applied = is_parcel AND tenant.packing_charge_enabled``, re-priced (refused
    below the amount paid). Closed bills are never in ``invoices``. Returns the bills."""
    from apps.billing.packing import packing_applies
    from apps.billing.services import set_invoice_packing

    order.is_parcel = bool(is_parcel)
    order.save(update_fields=["is_parcel", "updated_at"])
    applied = packing_applies(is_parcel=order.is_parcel, tenant=tenant)
    return [
        set_invoice_packing(tenant=tenant, invoice=invoice, applied=applied)
        for invoice in invoices
    ]


def audit_parcel(*, tenant: Tenant, order: Order, before: bool, invoices: list, actor=None,
                 request_id: str = "", via: str = "") -> None:
    from apps.audit.services import record_audit

    payload = {
        "number": order.number,
        "before": bool(before),
        "after": bool(order.is_parcel),
        "invoice_id": str(invoices[0].id) if invoices else "",
    }
    if len(invoices) > 1:  # split bills: every open bill that followed
        payload["invoice_ids"] = [str(inv.id) for inv in invoices]
    if via:
        payload["via"] = via
    record_audit(
        action="order.parcel",
        tenant=tenant,
        actor=actor,
        object_type="Order",
        object_id=str(order.id),
        request_id=request_id or "",
        payload=payload,
    )


class ParcelBillForbidden(PermissionError):
    """The order has an open bill (the toggle changes the amount due) and the caller may not
    bill (``billing_permissions.user_can_create_bills``) → 403 ``bill_forbidden``."""


@transaction.atomic
def set_order_parcel(
    *,
    tenant: Tenant,
    order: Order,
    is_parcel: bool,
    actor=None,
    request_id: str = "",
    can_change_bills: bool = True,
) -> Order:
    """``POST /orders/<id>/parcel/`` (packing-charge.md). Active orders only. Open bills follow
    (re-priced; refused when the new total < paid); closed bills never change. Locks: open
    invoices → order. A request that changes nothing writes no audit row.

    ``can_change_bills``: whether the caller has billing rights. Checked under the locks,
    only when the change would re-price an open bill (``ParcelBillForbidden``); with no open
    bill, ``Cap.ORDERS_WRITE`` (the view) is enough."""
    if order.tenant_id != tenant.id:
        raise ValueError("Order tenant mismatch")
    locked = lock_order_open_invoices(tenant, order.id)
    order = Order.objects.select_for_update().get(pk=order.pk, tenant=tenant)
    if order.status not in Order.ACTIVE_STATUSES:
        raise ValueError(
            f"{order.number} is {order.get_status_display().lower()} — "
            "the parcel flag can't be changed."
        )
    invoices = assert_open_invoices_locked(tenant, order, locked)
    before = bool(order.is_parcel)
    if before == bool(is_parcel):
        return order
    if invoices and not can_change_bills:
        raise ParcelBillForbidden("Changing the parcel flag re-prices the open bill.")
    invoices = apply_parcel_flag(tenant=tenant, order=order, is_parcel=is_parcel, invoices=invoices)
    audit_parcel(
        tenant=tenant, order=order, before=before, invoices=invoices, actor=actor,
        request_id=request_id,
    )
    return order


def finalize_order_if_fully_billed(*, tenant: Tenant, order: Order) -> bool:
    """Mark ``order`` billed + free its tables (primary and linked) when every active line
    is invoiced and none of those invoices is still open. Returns True when it closed."""
    from apps.billing.models import Invoice

    if order.status in Order.CLOSED_STATUSES:
        return False
    active = order.lines.exclude(status=OrderLine.Status.VOID)
    if active.filter(invoice__isnull=True).exists():
        return False
    inv_ids = list(
        active.exclude(invoice_id__isnull=True).values_list("invoice_id", flat=True).distinct()
    )
    if not inv_ids:
        return False
    if Invoice.objects.filter(id__in=inv_ids, status=Invoice.Status.OPEN).exists():
        return False
    order.status = Order.Status.BILLED
    order.save(update_fields=["status", "updated_at"])
    release_order_tables_if_idle(tenant=tenant, order=order)
    return True


def try_finalize_order_after_invoice_close(*, tenant: Tenant, invoice) -> None:
    """Mark order billed + free table only when every line is invoiced and all invoices closed."""
    order_ids = set(
        OrderLine.objects.for_tenant(tenant)
        .filter(invoice=invoice)
        .values_list("order_id", flat=True)
    )
    for oid in Order.objects.for_tenant(tenant).filter(invoice=invoice).values_list(
        "id", flat=True
    ):
        order_ids.add(oid)

    for order_id in order_ids:
        order = (
            Order.objects.for_tenant(tenant)
            .select_related("table")
            .filter(pk=order_id)
            .first()
        )
        if order is None or order.status in Order.CLOSED_STATUSES:
            continue
        finalize_order_if_fully_billed(tenant=tenant, order=order)
