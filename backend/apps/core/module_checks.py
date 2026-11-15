"""Stop-first checks, notes and kept-data counts for a module switch change
(plan-modules.md § Stop-first checks, § Ops API preview).

Read-only and tenant-scoped. Other apps' models are imported inside the functions (same
pattern as ``onboarding_services`` / ``shop_data_clear``): these are counts, not coupling.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable

from django.db.models import QuerySet
from django.utils import timezone

from apps.core.models import Branch, TaxProfile, Tenant, User
from apps.core.plan_modules import MODULE_BY_KEY, ON_NOTES, ordered


def _plural(n: int, one: str, many: str) -> str:
    return one if n == 1 else many


# --- facts ----------------------------------------------------------------------------


def open_table_ticket_count(tenant: Tenant) -> int:
    """Active orders on a table (primary or merged-in)."""
    from apps.core.shop_data_clear import open_table_tickets

    return open_table_tickets(tenant)


def open_till_count(tenant: Tenant) -> int:
    from apps.cashdesk.models import CashSession

    return (
        CashSession.objects.for_tenant(tenant)
        .filter(status=CashSession.Status.OPEN)
        .count()
    )


def active_branch_count(tenant: Tenant) -> int:
    return Branch.objects.filter(tenant=tenant, is_active=True).count()


def gst_registrations(tenant: Tenant) -> int:
    """GSTINs in use (shop + active branch overrides) while the regime charges GST. 0 = the
    shop is not GST registered for this check (composition / unregistered, or no GSTIN)."""
    if tenant.tax_regime not in (
        Tenant.TaxRegime.REGULAR,
        Tenant.TaxRegime.SPECIFIED_PREMISES,
    ):
        return 0
    gstins = {g.strip() for g in [tenant.gstin] if g and g.strip()}
    gstins |= {
        g.strip()
        for g in Branch.objects.filter(tenant=tenant, is_active=True)
        .exclude(gstin="")
        .values_list("gstin", flat=True)
        if g.strip()
    }
    return len(gstins)


def open_bill_count(tenant: Tenant) -> int:
    """Unpaid bills (open invoices) + active orders that have no open bill yet."""
    from apps.billing.models import Invoice
    from apps.orders.models import Order

    open_invoices = (
        Invoice.objects.for_tenant(tenant).filter(status=Invoice.Status.OPEN).count()
    )
    open_orders = (
        Order.objects.for_tenant(tenant)
        .filter(status__in=Order.ACTIVE_STATUSES)
        .exclude(invoice__status=Invoice.Status.OPEN)
        .count()
    )
    return open_invoices + open_orders


# --- blockers -------------------------------------------------------------------------


def _blocker(key: str, code: str, message: str, count: int) -> dict:
    return {"key": key, "code": code, "message": message, "count": count}


def blockers_for(
    tenant: Tenant, turn_off: Iterable[str], turn_on: Iterable[str] = ()
) -> list[dict]:
    """Every stop-first rule that applies to this change. A blocker applies to each key
    that turns off, cascade included (callers pass the full ``turn_off``)."""
    off = set(turn_off)
    on = set(turn_on)
    out: list[dict] = []
    if "tables.floor" in off:
        n = open_table_ticket_count(tenant)
        if n:
            out.append(
                _blocker(
                    "tables.floor",
                    "open_table_tickets",
                    f"Close {n} open table {_plural(n, 'ticket', 'tickets')} first.",
                    n,
                )
            )
    if "billing.day_close" in off:
        n = open_till_count(tenant)
        if n:
            out.append(
                _blocker("billing.day_close", "till_open", "Close today's till first.", n)
            )
    if "tenant.branches" in off:
        n = active_branch_count(tenant)
        if n > 1:
            out.append(
                _blocker(
                    "tenant.branches",
                    "extra_branches",
                    "Turn off extra branches first (keep one).",
                    n - 1,
                )
            )
    if "settings.tax" in off:
        n = gst_registrations(tenant)
        if n:
            out.append(
                _blocker(
                    "settings.tax",
                    "gst_registered",
                    "This shop is GST registered. Change its tax type to "
                    '"Not GST registered" or "Composition" first.',
                    n,
                )
            )
    if "settings.tax" in off or "settings.tax" in on:
        n = open_bill_count(tenant)
        if n:
            out.append(
                _blocker(
                    "settings.tax",
                    "open_bills",
                    f"Close or settle {n} open {_plural(n, 'bill', 'bills')} first, "
                    "so no bill changes GST halfway.",
                    n,
                )
            )
    return out


# --- notes ----------------------------------------------------------------------------


#: Off-notes that only make sense while another switch stays on (key → that switch).
_NOTE_NEEDS: dict[str, str] = {"orders.kds": "hardware.print"}  # "KOT still prints if Printers is on."


def notes_for(
    turn_off: Iterable[str],
    turn_on: Iterable[str] = (),
    after: Iterable[str] | None = None,
) -> list[dict]:
    """Good-to-know lines (never blocking): each module's off-note, then the on-notes.
    With ``after``, an off-note whose other switch ends up off is left out."""
    final = None if after is None else set(after)
    out = [
        {"key": key, "message": MODULE_BY_KEY[key].note}
        for key in ordered(turn_off)
        if MODULE_BY_KEY[key].note
        and (final is None or key not in _NOTE_NEEDS or _NOTE_NEEDS[key] in final)
    ]
    out += [
        {"key": key, "message": ON_NOTES[key]} for key in ordered(turn_on) if key in ON_NOTES
    ]
    return out


# --- kept-data counts -----------------------------------------------------------------


def _menu_items(t: Tenant) -> QuerySet:
    from apps.catalog.models import MenuItem

    return MenuItem.objects.for_tenant(t).filter(is_active=True)


def _tables(t: Tenant) -> QuerySet:
    from apps.tables.models import Table

    return Table.objects.for_tenant(t).filter(is_active=True)


def _reservations(t: Tenant) -> QuerySet:
    from apps.tables.models import Reservation

    return Reservation.objects.for_tenant(t).filter(
        status=Reservation.Status.BOOKED, starts_at__gte=timezone.now()
    )


def _stock_items(t: Tenant) -> QuerySet:
    from apps.inventory.models import StockItem

    return StockItem.objects.for_tenant(t).filter(is_active=True)


def _suppliers(t: Tenant) -> QuerySet:
    from apps.inventory.models import Supplier

    return Supplier.objects.for_tenant(t).filter(is_active=True)


def _open_pos(t: Tenant) -> QuerySet:
    from apps.inventory.models import PurchaseOrder

    S = PurchaseOrder.Status
    return PurchaseOrder.objects.for_tenant(t).filter(status__in=(S.DRAFT, S.ORDERED, S.PARTIAL))


def _waste(t: Tenant) -> QuerySet:
    from apps.inventory.models import StockMovement

    return StockMovement.objects.for_tenant(t).filter(kind=StockMovement.Kind.WASTE)


def _transfers(t: Tenant) -> QuerySet:
    from apps.inventory.models import StockTransfer

    return StockTransfer.objects.for_tenant(t)


def _staff(t: Tenant) -> QuerySet:
    return (
        User.objects.filter(tenant=t, is_active=True, can_sign_in=True)
        .exclude(role=User.Role.OWNER)
        .exclude(is_superuser=True)
    )


def _shifts(t: Tenant) -> QuerySet:
    from apps.core.models import StaffShift

    return StaffShift.objects.for_tenant(t)


def _branches(t: Tenant) -> QuerySet:
    return Branch.objects.filter(tenant=t, is_default=False)


def _print_apps(t: Tenant) -> QuerySet:
    from apps.printjobs.models import PrintAgent

    return PrintAgent.objects.for_tenant(t)


def _waiting_jobs(t: Tenant) -> QuerySet:
    from apps.printjobs.models import PrintJob

    S = PrintJob.Status
    return PrintJob.objects.for_tenant(t).filter(status__in=(S.PENDING, S.PRINTING))


def _devices(t: Tenant) -> QuerySet:
    from apps.biometric.models import AttendanceDevice

    return AttendanceDevice.objects.filter(tenant=t)


def _tax_rates(t: Tenant) -> QuerySet:
    return TaxProfile.objects.for_tenant(t).filter(is_active=True)


def _bills(t: Tenant) -> QuerySet:
    from apps.billing.models import Invoice

    return Invoice.objects.for_tenant(t).filter(status=Invoice.Status.CLOSED)


def _audit(t: Tenant) -> QuerySet:
    from apps.audit.models import AuditLog

    return AuditLog.objects.filter(tenant=t)


def _pay_rates(t: Tenant) -> QuerySet:
    from apps.payroll.models import PayRate

    return PayRate.objects.for_tenant(t)


def _expenses(t: Tenant) -> QuerySet:
    from apps.expenses.models import Expense

    return Expense.objects.for_tenant(t)


#: key → (one, many, rows) — the data a switch hides but keeps.
_COUNTS: tuple[tuple[str, str, str, Callable[[Tenant], QuerySet]], ...] = (
    ("catalog.menu", "menu item", "menu items", _menu_items),
    ("billing.bills", "bill", "bills", _bills),
    ("core.staff", "staff login", "staff logins", _staff),
    ("settings.tax", "tax rate", "tax rates", _tax_rates),
    ("tables.floor", "table", "tables", _tables),
    ("tables.reservations", "upcoming reservation", "upcoming reservations", _reservations),
    ("hardware.print", "print app", "print apps", _print_apps),
    ("hardware.print", "waiting print job", "waiting print jobs", _waiting_jobs),
    ("inventory.stock", "stock item", "stock items", _stock_items),
    ("inventory.purchasing", "supplier", "suppliers", _suppliers),
    ("inventory.purchasing", "open purchase order", "open purchase orders", _open_pos),
    ("inventory.waste", "waste entry", "waste entries", _waste),
    ("inventory.transfers", "transfer", "transfers", _transfers),
    ("staff.shifts", "shift", "shifts", _shifts),
    ("hr.biometric", "attendance machine", "attendance machines", _devices),
    ("hr.payroll", "pay rate", "pay rates", _pay_rates),
    ("tenant.branches", "extra branch", "extra branches", _branches),
    ("reports.audit", "audit entry", "audit entries", _audit),
    ("expenses.book", "expense entry", "expense entries", _expenses),
)


def counts_for(tenant: Tenant, turn_off: Iterable[str]) -> list[dict]:
    """``[{key, label, count}]`` of data kept but hidden for keys in ``turn_off``
    (catalog order; zero counts left out)."""
    off = set(turn_off)
    rows = []
    for key, one, many, query in _COUNTS:
        if key in off:
            n = query(tenant).count()
            rows.append({"key": key, "label": one if n == 1 else many, "count": n})
    order = {k: i for i, k in enumerate(ordered(off))}
    return sorted((r for r in rows if r["count"]), key=lambda r: order[r["key"]])
