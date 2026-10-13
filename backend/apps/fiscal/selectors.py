from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from django.db.models import Count, Q, Sum
from django.db.models.functions import Coalesce

from apps.core.models import Branch, Tenant
from apps.fiscal.models import CreditNote

DEFAULT_LIMIT = 50
MAX_LIMIT = 200


def get_credit_note(tenant: Tenant, note_id) -> CreditNote | None:
    return (
        CreditNote.objects.for_tenant(tenant)
        .select_related("created_by", "approved_by")
        .prefetch_related("lines")
        .filter(pk=note_id)
        .first()
    )


def search_credit_notes(tenant: Tenant, params) -> tuple[list[CreditNote], dict]:
    """``?invoice=&from=&to=&q=&branch=&limit=&offset=`` newest first."""
    qs = (
        CreditNote.objects.for_tenant(tenant)
        .select_related("created_by", "approved_by")
        .prefetch_related("lines")
    )
    invoice_id = (params.get("invoice") or "").strip()
    if invoice_id:
        try:
            qs = qs.filter(invoice_id=UUID(invoice_id))
        except ValueError:
            raise ValueError("invoice must be an invoice id")
    branch_id = (params.get("branch") or "").strip()
    if branch_id:
        try:
            qs = qs.filter(branch_id=UUID(branch_id))
        except ValueError:
            raise ValueError("branch must be a branch id")
    try:
        tz = ZoneInfo(tenant.timezone or "Asia/Kolkata")
    except Exception:
        tz = ZoneInfo("Asia/Kolkata")
    for key, lookup, edge in (("from", "issued_at__gte", time.min), ("to", "issued_at__lte", time.max)):
        raw = (params.get(key) or "").strip()
        if raw:
            try:
                day = date.fromisoformat(raw)
            except ValueError:
                raise ValueError(f"{key} must be YYYY-MM-DD")
            qs = qs.filter(**{lookup: datetime.combine(day, edge, tzinfo=tz)})
    q = (params.get("q") or "").strip()
    if q:
        qs = qs.filter(Q(number__icontains=q) | Q(original_invoice_number__icontains=q))

    def _int(name: str, default: int) -> int:
        raw = params.get(name)
        if raw in (None, ""):
            return default
        try:
            value = int(raw)
        except (TypeError, ValueError):
            raise ValueError(f"{name} must be an integer")
        if value < 0:
            raise ValueError(f"{name} must be ≥ 0")
        return value

    limit = min(_int("limit", DEFAULT_LIMIT) or DEFAULT_LIMIT, MAX_LIMIT)
    offset = _int("offset", 0)
    qs = qs.order_by("-issued_at")
    count = qs.count()
    rows = list(qs[offset : offset + limit])
    next_offset = offset + limit if offset + limit < count else None
    return rows, {"count": count, "limit": limit, "offset": offset, "next_offset": next_offset}


def credit_note_summary(
    *, tenant: Tenant, start: datetime, end: datetime, branch: Branch | None = None
) -> dict:
    """Credit notes issued in [start, end] — netted off the day report (reporting.md)."""
    qs = CreditNote.objects.for_tenant(tenant).filter(issued_at__gte=start, issued_at__lte=end)
    if branch is not None:
        qs = qs.filter(branch=branch)
    agg = qs.aggregate(
        n=Count("id"),
        total=Coalesce(Sum("total"), Decimal("0")),
        tax=Coalesce(Sum("tax_total"), Decimal("0")),
        taxable=Coalesce(Sum("taxable_total"), Decimal("0")),
    )
    by_method = {m: Decimal("0.00") for m in CreditNote.RefundMethod.values}
    for row in qs.values("refund_method").annotate(t=Coalesce(Sum("total"), Decimal("0"))):
        by_method[row["refund_method"]] = row["t"]
    return {
        "count": agg["n"] or 0,
        "total": agg["total"],
        "tax_total": agg["tax"],
        "taxable_total": agg["taxable"],
        "refunds_by_method": by_method,
    }
