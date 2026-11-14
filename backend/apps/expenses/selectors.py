"""Read-only expense sums other apps use (Day close, day report) — expenses.md.

Other apps call these functions, never the models: cash desk asks for a till's cash
expenses, reporting for a period's totals.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from django.db.models import Count, Q, QuerySet, Sum
from django.db.models.functions import Coalesce

from apps.expenses.models import Expense

ZERO = Decimal("0.00")
METHODS = ("cash", "upi")


def _q(value) -> Decimal:
    return Decimal(value or 0).quantize(Decimal("0.01"))


def active(qs: QuerySet) -> QuerySet:
    return qs.filter(status=Expense.Status.ACTIVE)


def session_cash_total(session) -> Decimal:
    """Σ active cash expenses linked to this till session (the "Expenses (cash)" line)."""
    total = active(Expense.objects.filter(tenant_id=session.tenant_id, cash_session=session)).filter(
        method=Expense.Method.CASH
    ).aggregate(t=Coalesce(Sum("amount"), Decimal("0")))["t"]
    return _q(total)


def session_expenses(session, start: datetime, end: datetime) -> tuple[dict, list[dict]]:
    """X / Z ``expenses`` block and ``expense_rows`` for a till session: the linked cash
    entries plus the branch's UPI entries saved inside the window. Active only."""
    qs = active(
        Expense.objects.filter(tenant_id=session.tenant_id).filter(
            Q(cash_session=session, method=Expense.Method.CASH)
            | Q(
                branch_id=session.branch_id,
                method=Expense.Method.UPI,
                created_at__gte=start,
                created_at__lte=end,
            )
        )
    ).select_related("created_by").order_by("created_at")
    block = {m: {"amount": ZERO, "count": 0} for m in METHODS}
    rows = []
    for e in qs:
        block[e.method]["amount"] += e.amount
        block[e.method]["count"] += 1
        rows.append(
            {
                "number": e.number,
                "type": e.type_name,
                "method": e.method,
                "amount": str(_q(e.amount)),
                "paid_to": e.paid_to,
                "by": e.created_by.login_name if e.created_by else "",
                "at": e.created_at.isoformat(),
            }
        )
    total = sum((v["amount"] for v in block.values()), ZERO)
    summary = {
        **{m: {"amount": str(_q(v["amount"])), "count": v["count"]} for m, v in block.items()},
        "total": str(_q(total)),
        "count": sum(v["count"] for v in block.values()),
    }
    return summary, rows


def period_summary(
    tenant, start: datetime, end: datetime, branch=None, *, include_salary: bool
) -> dict:
    """Day report ``expenses`` block: active entries saved in [start, end]."""
    qs = active(Expense.objects.for_tenant(tenant).filter(created_at__gte=start, created_at__lte=end))
    if branch is not None:
        qs = qs.filter(branch=branch)
    if not include_salary:
        qs = qs.filter(is_salary=False)
    by_method = {m: ZERO for m in METHODS}
    count = 0
    for row in qs.values("method").annotate(t=Coalesce(Sum("amount"), Decimal("0")), n=Count("id")):
        by_method[row["method"]] = _q(row["t"])
        count += row["n"]
    return {
        "count": count,
        "total": str(_q(sum(by_method.values(), ZERO))),
        "by_method": {m: str(v) for m, v in by_method.items()},
        "includes_salary": include_salary,
    }
