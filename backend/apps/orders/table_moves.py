"""Table moves: shift, merge, move lines — docs/v2/types/table-moves.md.

Locking: orders in id order, then tables in id order (``select_for_update``); every
check runs inside the lock. Lines on an invoice never move, and an order whose
``table_label`` changes must not have a closed bill (receipts read the label live).
"""
from __future__ import annotations

from collections import defaultdict
from uuid import UUID

from django.db import transaction

from apps.core.models import Tenant
from apps.orders.models import Order, OrderLine, OrderTable
from apps.tables import services as table_services
from apps.tables.models import Table

MAX_MERGE_SOURCES = 5
MAX_MOVE_LINES = 200
#: ``Order.table_label`` max_length — a long joined label is cut at a ``+``.
LABEL_MAX = 64

_TO_DELIVER = (OrderLine.Status.PREPARING, OrderLine.Status.READY)
_INVOICE_OPEN = "open"  # billing.Invoice.Status.OPEN (read through the FK, no model import)


class TableMoveError(ValueError):
    """Staff-readable refusal → 400 ``validation_error`` with this message."""


# --- messages (table-moves.md § Common rules) ----------------------------------

def _paid_msg(order: Order) -> str:
    return f"Part of {order.number} is already paid — moves are blocked after a bill closes."


def _open_bill_msg(order: Order) -> str:
    return f"Discard {order.number}'s open bill first."


# --- helpers ---------------------------------------------------------------------

def _lock_orders(tenant: Tenant, ids) -> dict:
    rows = (
        Order.objects.for_tenant(tenant)
        .filter(pk__in=set(ids))
        .select_for_update()
        .order_by("id")
    )
    return {o.id: o for o in rows}


def _lock_tables(tenant: Tenant, ids) -> dict:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    rows = (
        Table.objects.for_tenant(tenant).filter(pk__in=ids).select_for_update().order_by("id")
    )
    return {t.id: t for t in rows}


def _links(tenant: Tenant, order_ids) -> dict:
    """{order_id: [linked table ids in link order]}."""
    out: dict = defaultdict(list)
    for oid, tid in (
        OrderTable.objects.for_tenant(tenant)
        .filter(order_id__in=list(order_ids))
        .order_by("created_at")
        .values_list("order_id", "table_id")
    ):
        out[oid].append(tid)
    return out


def _bill_states(tenant: Tenant, order_ids) -> dict:
    """{order_id: {invoice status, ...}} over the order's lines and its ``invoice`` link."""
    out: dict = defaultdict(set)
    ids = list(order_ids)
    for oid, st in (
        OrderLine.objects.for_tenant(tenant)
        .filter(order_id__in=ids, invoice__isnull=False)
        .order_by()
        .values_list("order_id", "invoice__status")
        .distinct()
    ):
        out[oid].add(st)
    for oid, st in (
        Order.objects.for_tenant(tenant)
        .filter(pk__in=ids, invoice__isnull=False)
        .values_list("id", "invoice__status")
    ):
        out[oid].add(st)
    return out


def _has_closed_bill(states: set) -> bool:
    return any(st != _INVOICE_OPEN for st in states)


def _assert_active(order: Order) -> None:
    if order.status == Order.Status.MERGED:
        raise TableMoveError(f"{order.number} was merged into another ticket.")
    if order.status not in Order.ACTIVE_STATUSES:
        raise TableMoveError(
            f"{order.number} is {order.get_status_display().lower()} — only open tickets can move."
        )


def _same_branch(a, b) -> bool:
    return not (a.branch_id and b.branch_id and a.branch_id != b.branch_id)


def _assert_same_branch_order(order: Order, other: Order) -> None:
    if not _same_branch(order, other):
        raise TableMoveError(f"{other.number} is in another branch.")


def _assert_table_usable(tenant: Tenant, order: Order, table: Table) -> None:
    """Target table: active, same branch, not blocked, no booked reservation hold."""
    if not table.is_active:
        raise TableMoveError(f"{table.code} is not in use any more.")
    if not _same_branch(order, table):
        raise TableMoveError(f"{table.code} is in another branch.")
    if table.status == Table.Status.BLOCKED:
        raise TableMoveError(f"{table.code} is blocked.")
    try:  # same message as opening that table for a walk-in
        table_services.assert_table_openable_for_walk_in(tenant=tenant, table=table)
    except ValueError as exc:
        raise TableMoveError(str(exc)) from exc


def _join_label(codes: list[str]) -> str:
    label = "+".join(codes)
    if len(label) <= LABEL_MAX:
        return label
    out = codes[0][: LABEL_MAX - 3]
    for code in codes[1:]:
        if len(out) + 1 + len(code) > LABEL_MAX - 3:
            break
        out = f"{out}+{code}"
    return f"{out}+.."


def table_label_for(tenant: Tenant, order: Order) -> str:
    """Primary table code, then linked codes, joined with ``+`` ("T4+T3"). An order with
    no table keeps its label (takeaway / free text)."""
    ids = table_services.order_table_ids(order)
    if not ids:
        return order.table_label or "Takeaway"
    codes = dict(Table.objects.for_tenant(tenant).filter(pk__in=ids).values_list("id", "code"))
    return _join_label([codes[i] for i in ids if i in codes])


def recompute_order_status(order: Order) -> Order:
    """Status from the order's lines after lines arrived or left (table-moves.md).

    ``open`` stays open while nothing is fired; any pending / preparing line → in_kitchen
    (an ``open`` order that received fired lines, or a ``ready`` / ``served`` one that
    received pending / preparing lines); otherwise ready, or served when every line is.
    An order with no active line keeps its status.
    """
    if order.status not in Order.ACTIVE_STATUSES:
        return order
    statuses = set(
        order.lines.exclude(status=OrderLine.Status.VOID).values_list("status", flat=True)
    )
    if not statuses:
        return order
    if order.status == Order.Status.OPEN and statuses == {OrderLine.Status.PENDING}:
        return order
    if statuses & {OrderLine.Status.PENDING, OrderLine.Status.PREPARING}:
        new = Order.Status.IN_KITCHEN
    elif OrderLine.Status.READY in statuses:
        new = Order.Status.READY
    else:
        new = Order.Status.SERVED
    if new != order.status:
        order.status = new
        order.save(update_fields=["status", "updated_at"])
    return order


def _audit(*, tenant, actor, action, order, request_id, payload) -> None:
    from apps.audit.services import record_audit

    record_audit(
        action=action,
        tenant=tenant,
        actor=actor,
        object_type="Order",
        object_id=str(order.id),
        request_id=request_id or "",
        payload=payload,
    )


def _check_tenant(tenant: Tenant, *objs) -> None:
    for obj in objs:
        if obj is not None and obj.tenant_id != tenant.id:
            raise TableMoveError("Not found.")


# --- shift -----------------------------------------------------------------------

@transaction.atomic
def move_order_table(
    *, tenant: Tenant, order: Order, table: Table, actor=None, request_id: str = ""
) -> Order:
    """Shift ``order`` to a free ``table`` (takeaway → table allowed). Linked tables stay;
    the old primary table is released if idle. Fired lines still to deliver get a
    ``kot_move`` slip per station. A takeaway parcel shifted onto a table stops being a
    parcel (packing-charge.md): its open bill drops the packing charge, audited
    ``order.parcel`` (``via: move_table``)."""
    from apps.orders.services import (
        apply_parcel_flag,
        assert_open_invoices_locked,
        audit_parcel,
        lock_order_open_invoices,
    )

    _check_tenant(tenant, order, table)
    # A takeaway may carry an open bill whose packing must follow: lock it before the order
    # (invoice → order, like close / discard / the parcel endpoint).
    takeaway = (
        Order.objects.for_tenant(tenant).filter(pk=order.id).values_list("table_id", flat=True).first()
        is None
    )
    locked_invoices = lock_order_open_invoices(tenant, order.id) if takeaway else {}
    order = _lock_orders(tenant, [order.id]).get(order.id)
    if order is None:
        raise TableMoveError("Order not found.")
    _assert_active(order)
    parcel_off = order.table_id is None and order.is_parcel
    parcel_bills = (
        assert_open_invoices_locked(tenant, order, locked_invoices) if parcel_off else []
    )
    linked = _links(tenant, [order.id])[order.id]
    tables = _lock_tables(tenant, [table.id, order.table_id])
    target = tables.get(table.id)
    if target is None:
        raise TableMoveError("Table not found.")
    if target.id == order.table_id or target.id in linked:
        raise TableMoveError(f"{order.number} is already on {target.code}.")
    if not target.is_active or not _same_branch(order, target):
        _assert_table_usable(tenant, order, target)
    other = table_services.current_order_for_table(tenant, target)
    if other is not None:
        raise TableMoveError(f"{target.code} has {other.number} open — use Merge.")
    _assert_table_usable(tenant, order, target)
    # An open draft bill is fine (it reprints with the new table); a closed one is not.
    if _has_closed_bill(_bill_states(tenant, [order.id])[order.id]):
        raise TableMoveError(_paid_msg(order))

    from_label = order.table_label or "Takeaway"
    from_ids = table_services.order_table_ids(order)  # supplier printers of the old side
    from_table = tables.get(order.table_id)
    table_services.occupy_table(tenant=tenant, table=target)
    order.table = target
    order.table_label = table_label_for(tenant, order)
    order.save(update_fields=["table", "table_label", "updated_at"])
    if from_table is not None:
        table_services.release_table_if_idle(tenant=tenant, table=from_table)
    if parcel_off:  # the guests sat down (packing-charge.md)
        parcel_bills = apply_parcel_flag(
            tenant=tenant, order=order, is_parcel=False, invoices=parcel_bills
        )
        audit_parcel(
            tenant=tenant, order=order, before=True, invoices=parcel_bills, actor=actor,
            request_id=request_id, via="move_table",
        )

    from apps.printjobs.services import enqueue_kot_move_jobs

    enqueue_kot_move_jobs(
        tenant=tenant,
        order=order,
        lines=list(order.lines.filter(status__in=_TO_DELIVER).order_by("created_at", "id")),
        from_table=from_label,
        to_table=order.table_label,
        from_table_ids=from_ids,
    )
    _audit(
        tenant=tenant,
        actor=actor,
        action="order.move_table",
        order=order,
        request_id=request_id,
        payload={
            "number": order.number,
            "from_table": from_label,
            "to_table": order.table_label,
            "from_table_id": str(from_table.id) if from_table else "",
            "to_table_id": str(target.id),
        },
    )
    return order


# --- merge -----------------------------------------------------------------------

@transaction.atomic
def merge_orders(
    *,
    tenant: Tenant,
    target: Order,
    source_ids: list[UUID],
    actor=None,
    request_id: str = "",
) -> Order:
    """Merge 1–5 active orders into ``target``: every line (incl. void) moves, each source
    becomes ``merged`` (``merged_into = target``), and its primary + linked tables join
    the target as linked tables (they stay occupied). No kitchen slip."""
    _check_tenant(tenant, target)
    ids = list(dict.fromkeys(source_ids or []))
    if len(ids) != len(source_ids or []):
        raise TableMoveError("Each ticket can be merged only once.")
    if not 1 <= len(ids) <= MAX_MERGE_SOURCES:
        raise TableMoveError(f"Pick 1 to {MAX_MERGE_SOURCES} tickets to merge.")
    if target.id in ids:
        raise TableMoveError("A ticket can't be merged into itself.")

    locked = _lock_orders(tenant, [target.id, *ids])
    target = locked.get(target.id)
    if target is None:
        raise TableMoveError("Order not found.")
    missing = [i for i in ids if i not in locked]
    if missing:
        raise TableMoveError("Some tickets were not found.")
    sources = [locked[i] for i in ids]
    _assert_active(target)
    for src in sources:
        _assert_active(src)
        _assert_same_branch_order(target, src)

    links = _links(tenant, [target.id, *ids])
    incoming: list = []  # source tables → target, primary first per source
    for src in sources:
        for tid in ([src.table_id] if src.table_id else []) + links[src.id]:
            if tid not in incoming:
                incoming.append(tid)
    held = ([target.table_id] if target.table_id else []) + links[target.id]
    _lock_tables(tenant, held + incoming)

    states = _bill_states(tenant, [target.id, *ids])
    for src in sources:
        if _has_closed_bill(states[src.id]):
            raise TableMoveError(_paid_msg(src))
        if states[src.id]:
            raise TableMoveError(_open_bill_msg(src))
    new_tables = [tid for tid in incoming if tid not in held]
    if new_tables and _has_closed_bill(states[target.id]):
        raise TableMoveError(_paid_msg(target))  # its label (on a closed receipt) would change

    summary = []
    for src in sources:
        moved = OrderLine.objects.for_tenant(tenant).filter(order=src).update(order=target)
        summary.append({"number": src.number, "table_label": src.table_label, "lines": moved})
        src.status = Order.Status.MERGED
        src.merged_into = target
        src.save(update_fields=["status", "merged_into", "updated_at"])

    if new_tables and target.table_id is None:
        # Takeaway target joined by seated guests: the first incoming table becomes primary.
        target.table_id = new_tables.pop(0)
    for tid in new_tables:
        OrderTable.objects.get_or_create(tenant=tenant, order=target, table_id=tid)
    target.table_label = table_label_for(tenant, target)
    target.save(update_fields=["table", "table_label", "updated_at"])
    recompute_order_status(target)

    _audit(
        tenant=tenant,
        actor=actor,
        action="order.merge",
        order=target,
        request_id=request_id,
        payload={
            "number": target.number,
            "table_label": target.table_label,
            "sources": summary,
        },
    )
    return target


# --- move lines --------------------------------------------------------------------

@transaction.atomic
def move_order_lines(
    *,
    tenant: Tenant,
    source: Order,
    line_ids: list[UUID],
    to_order: Order | None = None,
    to_table: Table | None = None,
    actor=None,
    request_id: str = "",
) -> tuple[Order, Order]:
    """Move some lines of ``source`` to another active order, or to a free table (a new
    order is opened there). Seats and statuses are kept. When every non-void line leaves,
    the source becomes ``merged`` into the target and its tables are released if idle."""
    from apps.orders.services import create_order, finalize_order_if_fully_billed

    _check_tenant(tenant, source, to_order, to_table)
    if (to_order is None) == (to_table is None):
        raise TableMoveError("Pick either a ticket or a free table to move the items to.")
    ids = list(dict.fromkeys(line_ids or []))
    if not ids:
        raise TableMoveError("Pick the items to move.")
    if len(ids) > MAX_MOVE_LINES:
        raise TableMoveError(f"Move at most {MAX_MOVE_LINES} items at a time.")
    if to_order is not None and to_order.id == source.id:
        raise TableMoveError("Pick another ticket to move the items to.")

    locked = _lock_orders(tenant, [source.id] + ([to_order.id] if to_order else []))
    source = locked.get(source.id)
    if source is None:
        raise TableMoveError("Order not found.")
    _assert_active(source)
    target = None
    if to_order is not None:
        target = locked.get(to_order.id)
        if target is None:
            raise TableMoveError("Ticket not found.")
        _assert_active(target)
        _assert_same_branch_order(source, target)
    held = table_services.order_table_ids(source)
    tables = _lock_tables(tenant, held + ([to_table.id] if to_table else []))

    lines = list(
        OrderLine.objects.for_tenant(tenant)
        .filter(pk__in=ids, order=source)
        .select_related("invoice")
        .order_by("created_at", "id")
    )
    if len(lines) != len(ids):
        raise TableMoveError(f"Some items are not on {source.number}.")
    if any(line.status == OrderLine.Status.VOID for line in lines):
        raise TableMoveError("Voided items can't move.")
    billed = [line for line in lines if line.invoice_id]
    if billed:
        if any(line.invoice.status == _INVOICE_OPEN for line in billed):
            raise TableMoveError(_open_bill_msg(source))
        raise TableMoveError("Paid items can't move.")

    if to_table is not None:
        table = tables.get(to_table.id)
        if table is None:
            raise TableMoveError("Table not found.")
        if not table.is_active or not _same_branch(source, table):
            _assert_table_usable(tenant, source, table)
        other = table_services.current_order_for_table(tenant, table)
        if other is not None:
            if other.id == source.id:
                raise TableMoveError(f"Those items are already on {table.code}.")
            raise TableMoveError(f"{table.code} has {other.number} open — pick that order.")
        _assert_table_usable(tenant, source, table)
        try:
            # staff-sales.md: the new ticket stays with whoever took the source order.
            target = create_order(
                tenant=tenant, table=table, branch=source.branch, taken_by=source.taken_by
            )
        except ValueError as exc:
            raise TableMoveError(str(exc)) from exc

    from_label = source.table_label or "Takeaway"
    from_ids = table_services.order_table_ids(source)  # supplier printers of the old side
    OrderLine.objects.for_tenant(tenant).filter(pk__in=[line.id for line in lines]).update(
        order=target
    )
    for line in lines:
        line.order = target

    if not source.lines.exclude(status=OrderLine.Status.VOID).exists():
        source.status = Order.Status.MERGED
        source.merged_into = target
        source.save(update_fields=["status", "merged_into", "updated_at"])
        table_services.release_order_tables_if_idle(tenant=tenant, order=source)
    else:
        recompute_order_status(source)
        # Its unbilled items left and every remaining one is on a closed bill → billed.
        finalize_order_if_fully_billed(tenant=tenant, order=source)
    recompute_order_status(target)

    from apps.printjobs.services import enqueue_kot_move_jobs

    enqueue_kot_move_jobs(
        tenant=tenant,
        order=target,
        lines=lines,
        from_table=from_label,
        to_table=target.table_label,
        order_number=source.number,
        to_order_number=target.number,
        from_table_ids=from_ids,
    )
    _audit(
        tenant=tenant,
        actor=actor,
        action="order.move_lines",
        order=source,
        request_id=request_id,
        payload={
            "from": source.number,
            "to": target.number,
            "to_order_id": str(target.id),
            "from_table": from_label,
            "to_table": target.table_label,
            "new_order": to_table is not None,
            "lines": [
                {"name": line.name_snapshot, "quantity": str(line.quantity), "status": line.status}
                for line in lines
            ],
        },
    )
    return source, target
