"""Superadmin: reset a trial shop for go-live (ops-admin.md § Reset a shop for go-live).

A shop that billed while it was being set up starts clean: its test bills, orders and other
activity are deleted for good, bill and token numbers start again at 1, and the menu,
settings and printers stay. Only a ``trial`` shop: a live or expired shop's bills are GST
records.

Every shop-owned model is listed once, in ``WIPED`` or ``KEPT``; a test fails for a new
model that is in neither, so nobody forgets to decide what a reset does with it.

The shop's audit log goes too (its test voids would otherwise stay on the dashboard), except
the rows of resets: ``AuditLog`` links to the shop with SET_NULL, so it is not in
``delete_order()`` and is handled on its own (``LOG_LABEL``).
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime

from django.db import models, transaction

from apps.core.models import Tenant, User
from apps.core.shop_delete import delete_order

BLOCK_NOT_TRIAL = "shop_not_trial"

BLOCK_MESSAGES = {
    BLOCK_NOT_TRIAL: (
        "Only a trial shop can be reset. A live or expired shop's bills are GST records "
        "and must be kept."
    ),
}

# (group key, label, models): what a reset deletes, in the order the panel lists it.
WIPED_GROUPS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("bills", "Bills", ("billing.Invoice", "billing.InvoiceLine", "billing.Payment")),
    (
        "orders",
        "Orders",
        # core.RunningNumber: ORD- / PO- / RCV- / XFR- counters restart at 1 (running-numbers.md)
        ("orders.Order", "orders.OrderLine", "orders.OrderTable", "orders.TokenSequence", "core.RunningNumber"),
    ),
    ("credit_notes", "Credit notes", ("fiscal.CreditNote", "fiscal.CreditNoteLine")),
    ("cash_desk", "Cash desk", ("cashdesk.CashSession", "cashdesk.CashMovement", "cashdesk.ZReport")),
    # Expense / salary vouchers (expenses.md); the V- counter goes with core.RunningNumber.
    ("expenses", "Expenses", ("expenses.Expense",)),
    # Payroll bonus / cut and locked months (payroll.md); pay rates are setup and stay.
    ("payroll", "Payroll bonus / cut and locks", ("payroll.PayAdjustment", "payroll.PayrollMonth")),
    (
        "stock_activity",
        "Stock activity",
        (
            "inventory.StockMovement",
            "inventory.PurchaseOrder",
            "inventory.PurchaseOrderLine",
            "inventory.StockReceive",
            "inventory.StockReceiveLine",
            "inventory.StockTransfer",
            "inventory.StockTransferLine",
        ),
    ),
    ("reservations", "Reservations", ("tables.Reservation",)),
    ("promotions", "Promoted dish history", ("catalog.MenuItemPromotion",)),
    (
        "attendance",
        "Clock-ins and punches",
        ("core.AttendanceRequest", "core.StaffShift", "biometric.AttendanceEvent"),
    ),
    ("print_jobs", "Print jobs", ("printjobs.PrintJob",)),
    ("sync", "Offline sync records", ("sync.SyncTransaction", "sync.IdempotencyRecord")),
    # A reset deletes the demo's bills with the rest, so its record goes too (Load demo works
    # again afterwards) — ops-admin.md § Full demo.
    ("demo", "Demo loads", ("core.DemoActivity",)),
)

# The model whose rows a group's count shows (the rest of the group are its lines).
_GROUP_HEADLINE = {
    "bills": "billing.Invoice",
    "orders": "orders.Order",
    "credit_notes": "fiscal.CreditNote",
    "cash_desk": "cashdesk.CashSession",
    "reservations": "tables.Reservation",
    "print_jobs": "printjobs.PrintJob",
}

WIPED: frozenset[str] = frozenset(label for _, _, labels in WIPED_GROUPS for label in labels)

RESET_ACTION = "tenant.reset"
LOG_LABEL = "audit.AuditLog"
LOG_GROUP = ("audit_log", "Audit log rows")

KEPT: frozenset[str] = frozenset(
    {
        # shop setup
        "core.Branch",
        "core.TaxProfile",
        "core.User",  # owners always; other staff only go with remove_staff
        "core.ShopDataClear",
        "fiscal.DocumentSequence",  # kept, next_value → 1 (a branch's series letters stay)
        # menu
        "catalog.Category",
        "catalog.MenuItem",
        "catalog.MenuItemVariant",
        "catalog.ModifierGroup",
        "catalog.ModifierOption",
        "catalog.MenuItemModifierGroup",
        "catalog.KitchenNote",
        "catalog.KitchenNoteCategory",
        # floor and stock setup
        "tables.Table",  # status → free
        "inventory.StockItem",  # qty_on_hand → 0
        "inventory.Supplier",
        "inventory.RecipeComponent",
        # printers: the print app keeps its token
        "printjobs.PrintStation",
        "printjobs.BranchPrintSettings",
        "printjobs.PrintAgent",
        "printjobs.PrintAgentLog",  # support diagnostics (print-jobs.md § Print app log)
        # attendance setup
        "biometric.AttendanceSettings",
        "biometric.StaffBiometricConsent",
        "biometric.StaffWorkHours",
        # expenses setup (expenses.md): the shop's types, voucher switch, monthly salaries
        "expenses.ExpenseType",
        "expenses.ExpenseSettings",
        "expenses.StaffSalary",
        # payroll setup (payroll.md)
        "payroll.PayRate",
        # production setup (production-vs-sales.md): recipes and per-dish settings
        "production.ProductionDish",
        "production.ProductionRecipeLine",
    }
)


class ShopResetBlocked(Exception):
    def __init__(self, code: str):
        super().__init__(BLOCK_MESSAGES[code])
        self.code = code


def reset_blocker(tenant: Tenant) -> str | None:
    """Why this shop can't be reset right now, or None."""
    if tenant.status != Tenant.Status.TRIAL:
        return BLOCK_NOT_TRIAL
    return None


def _removable_staff(tenant: Tenant) -> models.QuerySet:
    return User.objects.filter(tenant=tenant, is_superuser=False).exclude(role=User.Role.OWNER)


def _wiped_order() -> list[tuple[type[models.Model], str]]:
    """Wiped models in a delete order that never trips a PROTECT (shop_delete.delete_order)."""
    return [(model, field) for model, field in delete_order() if model._meta.label in WIPED]


def _log_rows(tenant: Tenant, before: datetime | None = None) -> models.QuerySet:
    """The shop's audit rows a reset deletes: all but the rows of resets (so the log always
    shows when a shop was reset); with ``before``, only rows written before it."""
    from apps.audit.models import AuditLog

    rows = AuditLog.objects.filter(tenant=tenant).exclude(action=RESET_ACTION)
    return rows if before is None else rows.filter(created_at__lt=before)


def _group_counts(counts: dict[str, int]) -> list[dict]:
    """Per-model row counts → the panel's groups (headline model, or the whole group)."""
    groups = []
    for key, label, labels in WIPED_GROUPS:
        headline = _GROUP_HEADLINE.get(key)
        count = counts.get(headline, 0) if headline else sum(counts.get(lbl, 0) for lbl in labels)
        groups.append({"key": key, "label": label, "count": count})
    groups.append({"key": LOG_GROUP[0], "label": LOG_GROUP[1], "count": counts.get(LOG_LABEL, 0)})
    return groups


def _next_bill_no(tenant: Tenant) -> int | None:
    from apps.fiscal.models import DocKind, DocumentSequence

    return (
        DocumentSequence.objects.for_tenant(tenant)
        .exclude(doc_kind=DocKind.CREDIT_NOTE)
        .aggregate(n=models.Max("next_value"))["n"]
    )


def reset_preview(tenant: Tenant) -> dict:
    """What a reset would delete now (GET)."""
    counts = {
        model._meta.label: model._base_manager.filter(**{field: tenant}).count()
        for model, field in _wiped_order()
    }
    counts[LOG_LABEL] = _log_rows(tenant).count()
    return {
        "blocked": reset_blocker(tenant),
        "groups": _group_counts(counts),
        "staff_logins": _removable_staff(tenant).count(),
        "next_bill_no": _next_bill_no(tenant),
    }


def reset_shop(
    tenant: Tenant,
    *,
    confirm_slug: str,
    remove_staff: bool = False,
    actor: User | None,
    request_id: str = "",
) -> dict:
    """Delete the shop's activity and keep its setup. Raises ``ShopResetBlocked`` or
    ``ValueError`` (wrong confirm code). Audited ``tenant.reset``."""
    from apps.audit.services import record_audit
    from apps.fiscal.models import DocumentSequence
    from apps.inventory.models import StockItem
    from apps.tables.models import Table

    if (confirm_slug or "").strip().lower() != tenant.slug:
        raise ValueError("Type the shop code exactly to confirm")

    with transaction.atomic():
        tenant = Tenant.objects.select_for_update().get(pk=tenant.pk)
        blocker = reset_blocker(tenant)
        if blocker:
            raise ShopResetBlocked(blocker)

        deleted: Counter[str] = Counter()
        for model, field in _wiped_order():
            _, per_model = model._base_manager.filter(**{field: tenant}).delete()
            deleted.update({label: n for label, n in per_model.items() if n})

        staff_removed = 0
        if remove_staff:
            staff_removed = _removable_staff(tenant).count()
            _, per_model = _removable_staff(tenant).delete()
            deleted.update({label: n for label, n in per_model.items() if n})

        # Last, so rows written by the deletes above go too; this reset's own row comes after.
        _, per_model = _log_rows(tenant).delete()
        deleted.update({label: n for label, n in per_model.items() if n})

        sequences_reset = (
            DocumentSequence.objects.for_tenant(tenant).exclude(next_value=1).update(next_value=1)
        )
        stock_items_zeroed = (
            StockItem._base_manager.filter(tenant=tenant).exclude(qty_on_hand=0).update(qty_on_hand=0)
        )
        tables_freed = (
            Table._base_manager.filter(tenant=tenant)
            .exclude(status__in=(Table.Status.FREE, Table.Status.BLOCKED))
            .update(status=Table.Status.FREE)
        )

        record_audit(
            action=RESET_ACTION,
            tenant=tenant,
            actor=actor,
            object_type="Tenant",
            object_id=str(tenant.pk),
            request_id=request_id,
            payload={
                "remove_staff": bool(remove_staff),
                "deleted": dict(sorted(deleted.items())),
                "staff_removed": staff_removed,
                "sequences_reset": sequences_reset,
                "stock_items_zeroed": stock_items_zeroed,
                "tables_freed": tables_freed,
            },
        )

    return {
        "groups": _group_counts(deleted),
        "staff_removed": staff_removed,
        "stock_items_zeroed": stock_items_zeroed,
        "tables_freed": tables_freed,
    }


# --- shops reset before the reset cleared the log ---------------------------------------


def old_log_before_reset(tenant: Tenant) -> tuple[datetime, Counter[str]]:
    """The shop's latest reset time and, per action, the log rows written before it (which
    a reset deletes today). Raises ``ValueError`` when the shop was never reset."""
    from apps.audit.models import AuditLog

    last = (
        AuditLog.objects.filter(tenant=tenant, action=RESET_ACTION)
        .order_by("-created_at")
        .values_list("created_at", flat=True)
        .first()
    )
    if last is None:
        raise ValueError(f"{tenant.slug} was never reset for go-live")
    by_action = Counter(_log_rows(tenant, before=last).values_list("action", flat=True))
    return last, by_action


def clear_old_log_before_reset(tenant: Tenant, *, actor: User | None = None) -> int:
    """Delete the log rows from before the shop's latest reset (bills and anything after the
    reset stay). Raises ``ValueError``. Audited ``tenant.reset.log_cleared``."""
    from apps.audit.services import record_audit

    with transaction.atomic():
        tenant = Tenant.objects.select_for_update().get(pk=tenant.pk)
        reset_at, _ = old_log_before_reset(tenant)
        n, _ = _log_rows(tenant, before=reset_at).delete()
        if n:
            record_audit(
                action="tenant.reset.log_cleared",
                tenant=tenant,
                actor=actor,
                object_type="Tenant",
                object_id=str(tenant.pk),
                payload={"deleted": n, "reset_at": reset_at.isoformat()},
            )
    return n

