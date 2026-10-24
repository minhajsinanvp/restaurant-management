from __future__ import annotations

from uuid import UUID

from django.db.models import Prefetch

from apps.billing.models import Invoice, Payment
from apps.core.models import Tenant


def with_invoice_relations(qs):
    """Everything ``InvoiceSerializer`` reads without N+1: the shop (tax display), lines,
    payments and who took the bill / each payment (staff-sales.md)."""
    return qs.select_related("tenant", "taken_by").prefetch_related(
        "lines",
        Prefetch("payments", queryset=Payment.objects.select_related("received_by")),
    )


def list_invoices(tenant: Tenant, *, status: str | None = None):
    qs = with_invoice_relations(Invoice.objects.for_tenant(tenant))
    if status:
        qs = qs.filter(status=status)
    return qs


def get_invoice(tenant: Tenant, invoice_id: UUID) -> Invoice | None:
    return with_invoice_relations(Invoice.objects.for_tenant(tenant)).filter(pk=invoice_id).first()


#: ``GET /billing/invoices/unpaid/`` returns at most this many open bills (quick-bill.md).
UNPAID_BILLS_CAP = 100


def list_unpaid_invoices(tenant: Tenant, *, branch=None) -> list[Invoice]:
    """Open bills of ``branch`` (the request branch; ``None`` = every branch), oldest first,
    at most ``UNPAID_BILLS_CAP`` (quick-bill.md § Unpaid bills). Each row gets
    ``unpaid_order``: the order the bill came from (``Order.invoice``, newest first; else a
    line's order for a split bill), loaded in two queries for the page, no N+1."""
    from apps.core.branch_services import scope_to_branch
    from apps.orders.models import Order, OrderLine

    qs = (
        Invoice.objects.for_tenant(tenant)
        .filter(status=Invoice.Status.OPEN)
        .select_related("taken_by")
        .prefetch_related("payments")
    )
    rows = list(scope_to_branch(qs, branch).order_by("created_at", "id")[:UNPAID_BILLS_CAP])
    ids = [inv.id for inv in rows]
    orders: dict = {}
    for order in (
        Order.objects.for_tenant(tenant).filter(invoice_id__in=ids).order_by("created_at")
    ):
        orders[order.invoice_id] = order  # newest wins, like receipt._linked_order
    missing = [i for i in ids if i not in orders]
    if missing:
        # One line per bill (Postgres DISTINCT ON): its first line's order.
        for line in (
            OrderLine.objects.for_tenant(tenant)
            .filter(invoice_id__in=missing)
            .select_related("order")
            .order_by("invoice_id", "created_at", "id")
            .distinct("invoice_id")
        ):
            orders[line.invoice_id] = line.order
    for inv in rows:
        inv.unpaid_order = orders.get(inv.id)
    return rows


def invoice_is_no_charge(invoice: Invoice) -> bool:
    """Whole bill on the house (line-discounts.md): total 0 and every line complimentary.
    Reads ``invoice.lines.all()`` (prefetched by ``get_invoice``)."""
    from apps.billing.line_discounts import LineDiscountType

    if invoice.total != 0:
        return False
    lines = list(invoice.lines.all())
    return bool(lines) and all(ln.discount_type == LineDiscountType.NC for ln in lines)


HISTORY_DEFAULT_LIMIT = 50
HISTORY_MAX_LIMIT = 200


def _parse_int(raw, *, default: int, name: str) -> int:
    if raw in (None, ""):
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be an integer")
    if value < 0:
        raise ValueError(f"{name} must be ≥ 0")
    return value


def search_invoices(tenant: Tenant, params, *, request=None) -> tuple[list[Invoice], dict]:
    """
    Bill history (billing.md): newest first by ``closed_at`` (else ``created_at``).

    ``status`` (one or comma list of open/closed/void), ``from`` / ``to`` (YYYY-MM-DD in
    shop timezone, inclusive), ``q`` (number or buyer name/phone/GSTIN), ``branch``
    (branch id), ``taken_by`` (staff id, ``me`` = the ``request`` user, or ``none``;
    staff-sales.md), ``limit`` (default 50, max 200), ``offset``. Returns (rows, page meta).
    """
    from datetime import date, datetime, time
    from zoneinfo import ZoneInfo

    from django.db.models import Q
    from django.db.models.functions import Coalesce

    from apps.core.staff_attribution import filter_taken_by, parse_taken_by

    qs = with_invoice_relations(
        Invoice.objects.for_tenant(tenant).annotate(doc_at=Coalesce("closed_at", "created_at"))
    )
    raw_status = (params.get("status") or "").strip()
    if raw_status:
        statuses = [s.strip() for s in raw_status.split(",") if s.strip()]
        bad = [s for s in statuses if s not in Invoice.Status.values]
        if bad:
            raise ValueError(f"Unknown status: {', '.join(bad)}")
        qs = qs.filter(status__in=statuses)

    try:
        tz = ZoneInfo(tenant.timezone or "Asia/Kolkata")
    except Exception:
        tz = ZoneInfo("Asia/Kolkata")
    for key, lookup, edge in (("from", "doc_at__gte", time.min), ("to", "doc_at__lte", time.max)):
        raw = (params.get(key) or "").strip()
        if not raw:
            continue
        try:
            day = date.fromisoformat(raw)
        except ValueError:
            raise ValueError(f"{key} must be YYYY-MM-DD")
        qs = qs.filter(**{lookup: datetime.combine(day, edge, tzinfo=tz)})

    q = (params.get("q") or "").strip()
    if q:
        qs = qs.filter(
            Q(number__icontains=q)
            | Q(buyer_name__icontains=q)
            | Q(buyer_phone__icontains=q)
            | Q(buyer_gstin__icontains=q)
        )

    branch_id = (params.get("branch") or "").strip()
    if branch_id:
        try:
            qs = qs.filter(branch_id=UUID(branch_id))
        except ValueError:
            raise ValueError("branch must be a branch id")

    qs = filter_taken_by(qs, parse_taken_by(params.get("taken_by"), request=request))

    limit = min(
        _parse_int(params.get("limit"), default=HISTORY_DEFAULT_LIMIT, name="limit")
        or HISTORY_DEFAULT_LIMIT,
        HISTORY_MAX_LIMIT,
    )
    offset = _parse_int(params.get("offset"), default=0, name="offset")
    qs = qs.order_by("-doc_at", "-created_at")
    count = qs.count()
    rows = list(qs[offset : offset + limit])
    from apps.core.pagination import page_meta

    page = page_meta(limit=limit, offset=offset, count=count)
    # Top-level keys kept for lib/bills.ts; ``pagination`` is the shared shape (api-envelope.md).
    return rows, {**page, "pagination": page}
