"""Voids in a period, counted from the audit log (reporting.md § Voids).

One void = one audit row of ``VOID_ACTIONS``, so the dashboard tile, Reports and Admin → Audit
log (Action "Voids", same dates) agree. Part removals (3 tea → 2) count too: they leave no void
line behind, only their audit row.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation
from uuid import UUID

from apps.audit.groups import VOID_ACTIONS
from apps.audit.models import AuditLog
from apps.core.branch_services import scope_to_branch
from apps.core.models import Branch, Tenant
from apps.orders.models import Order


def _dec(raw) -> Decimal:
    try:
        return Decimal(str(raw))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal("0")


def void_quantity(action: str, payload: dict) -> Decimal:
    """Items one void row took off (reporting.md § Voids table)."""
    if action == "order.line.void":
        return _dec(payload.get("quantity"))
    if action == "order.line.quantity_decrease":
        return _dec(payload.get("voided_quantity"))
    key = "quantity_removed" if action == "invoice.remove_items" else "quantity"
    lines = payload.get("lines")
    if not isinstance(lines, list):
        return Decimal("0")
    return sum((_dec(ln.get(key)) for ln in lines if isinstance(ln, dict)), Decimal("0"))


def _order_id(action: str, row_object_id: str, payload: dict) -> str:
    return row_object_id if action == "order.cancel" else str(payload.get("order_id") or "")


def _is_uuid(raw: str) -> bool:
    try:
        UUID(raw)
        return True
    except ValueError:
        return False


def voids_summary(
    tenant: Tenant, start: datetime, end: datetime, branch: Branch | None = None
) -> dict:
    """``{"count": int, "qty": Decimal}`` for void rows written in ``[start, end]``; with
    ``branch``, only rows whose order is in it. Two queries whatever the number of voids."""
    rows = list(
        AuditLog.objects.filter(
            tenant=tenant,
            action__in=VOID_ACTIONS,
            created_at__gte=start,
            created_at__lte=end,
        ).values_list("action", "object_id", "payload")
    )
    if branch is not None:
        ids = {_order_id(a, oid, p or {}) for a, oid, p in rows}
        in_branch = {
            str(pk)
            for pk in scope_to_branch(
                Order.objects.for_tenant(tenant).filter(pk__in=[i for i in ids if _is_uuid(i)]),
                branch,
            ).values_list("pk", flat=True)
        }
        rows = [r for r in rows if _order_id(r[0], r[1], r[2] or {}) in in_branch]
    qty = sum((void_quantity(a, p or {}) for a, _oid, p in rows), Decimal("0"))
    return {"count": len(rows), "qty": qty}
