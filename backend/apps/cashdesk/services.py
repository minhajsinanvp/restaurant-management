"""Day close: till sessions, petty cash, X / Z reports — docs/v2/types/day-close.md.

Business date
-------------
A session's ``business_date`` is fixed when it opens: the tenant-local date of
``opened_at`` minus ``DAY_CUTOFF_HOUR`` hours. With the default 05:00 cutoff, a session
opened at 01:30 on the 14th belongs to business day the 13th (late-night service).
Override with ``settings.CASHDESK_DAY_CUTOFF_HOUR`` until a per-branch setting exists.

Expected cash
-------------
opening float + cash payments (+ cash tips) + pay-ins − pay-outs − cash refunds − cash
expenses, over the session window [opened_at, closed_at or now], for bills on the session
branch. Cash expenses = active cash entries of the Expenses book linked to this session
(expenses.md § Day close effect).
"""
from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.apps import apps as django_apps
from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Max, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.cashdesk import selectors
from apps.cashdesk.models import CashMovement, CashSession, ZReport
from apps.core.models import Branch, Tenant, User

DAY_CUTOFF_HOUR: int = int(getattr(settings, "CASHDESK_DAY_CUTOFF_HOUR", 5))
# |variance| above this needs Approval.CASH_VARIANCE (cashier) — owners/managers self-approve.
VARIANCE_APPROVAL_THRESHOLD = Decimal(str(getattr(settings, "CASHDESK_VARIANCE_THRESHOLD", "100.00")))
MAX_AMOUNT = Decimal("10000000")


class OpenBillsError(ValueError):
    def __init__(self, bills: list[dict]):
        super().__init__(f"{len(bills)} bill(s) still open — settle or discard them first")
        self.bills = bills


class VarianceApprovalNeeded(Exception):
    """Variance over the threshold and no approver passed (view asks for CASH_VARIANCE)."""


def _money(value) -> Decimal:
    return Decimal(value or 0).quantize(Decimal("0.01"))


def business_date_for(tenant: Tenant, at: datetime | None = None):
    tz = ZoneInfo(tenant.timezone or "Asia/Kolkata")
    local = (at or timezone.now()).astimezone(tz)
    return (local - timedelta(hours=DAY_CUTOFF_HOUR)).date()


def current_session(tenant: Tenant, branch: Branch) -> CashSession | None:
    return (
        CashSession.objects.for_tenant(tenant)
        .filter(branch=branch, status=CashSession.Status.OPEN)
        .first()
    )


def _check_amount(amount: Decimal, *, field: str, allow_zero: bool = True) -> Decimal:
    amount = _money(amount)
    if amount < 0 or (not allow_zero and amount == 0):
        raise ValueError(f"{field} must be {'≥ 0' if allow_zero else 'positive'}")
    if amount > MAX_AMOUNT:
        raise ValueError(f"{field} is too large")
    return amount


@transaction.atomic
def open_session(
    *,
    tenant: Tenant,
    branch: Branch,
    user: User,
    opening_float: Decimal,
    terminal_label: str = "",
    notes: str = "",
    at: datetime | None = None,
) -> CashSession:
    if branch.tenant_id != tenant.id:
        raise ValueError("Branch belongs to another shop")
    if current_session(tenant, branch) is not None:
        raise ValueError("A till session is already open for this branch")
    now = at or timezone.now()
    try:
        with transaction.atomic():
            return CashSession.objects.create(
                tenant=tenant,
                branch=branch,
                terminal_label=(terminal_label or "")[:64],
                business_date=business_date_for(tenant, now),
                currency_code=getattr(tenant, "currency_code", "") or "INR",
                opened_by=user,
                opened_at=now,
                opening_float=_check_amount(opening_float, field="opening_float"),
                notes=notes or "",
            )
    except IntegrityError:
        raise ValueError("A till session is already open for this branch")


@transaction.atomic
def add_movement(
    *, tenant: Tenant, session: CashSession, user: User, kind: str, amount: Decimal, reason: str
) -> CashMovement:
    if session.tenant_id != tenant.id:
        raise ValueError("Session belongs to another shop")
    session = CashSession.objects.select_for_update().get(pk=session.pk)
    if session.status != CashSession.Status.OPEN:
        raise ValueError("Till session is closed")
    if kind not in CashMovement.Kind.values:
        raise ValueError("kind must be pay_in or pay_out")
    reason = (reason or "").strip()
    if len(reason) < 3:
        raise ValueError("reason required (min 3 characters)")
    return CashMovement.objects.create(
        tenant=tenant,
        session=session,
        kind=kind,
        amount=_check_amount(amount, field="amount", allow_zero=False),
        reason=reason[:255],
        created_by=user,
    )


def _movement_totals(session: CashSession) -> tuple[Decimal, Decimal]:
    rows = {
        r["kind"]: r["t"]
        for r in session.movements.values("kind").annotate(t=Coalesce(Sum("amount"), Decimal("0")))
    }
    return _money(rows.get("pay_in")), _money(rows.get("pay_out"))


def _expenses_cash(session: CashSession) -> Decimal:
    """Active cash expenses linked to this till (``apps.expenses``; zero without the app)."""
    if not django_apps.is_installed("apps.expenses"):
        return Decimal("0.00")
    from apps.expenses.selectors import session_cash_total

    return session_cash_total(session)


def _session_expenses(session: CashSession, start: datetime, end: datetime) -> tuple[dict, list]:
    if not django_apps.is_installed("apps.expenses"):
        return {}, []
    from apps.expenses.selectors import session_expenses

    return session_expenses(session, start, end)


def lock_open_session(tenant: Tenant, branch: Branch) -> CashSession | None:
    """The branch's open till, row-locked (caller is inside a transaction), or None. Used by
    the Expenses book so a cash entry and a till close never cross."""
    return (
        CashSession.objects.select_for_update()
        .filter(tenant=tenant, branch=branch, status=CashSession.Status.OPEN)
        .first()
    )


def expected_cash(session: CashSession, *, end: datetime | None = None) -> dict:
    end = end or session.closed_at or timezone.now()
    pays = selectors.payments_by_method(session.tenant, session.branch, session.opened_at, end)
    refunds = selectors.refunds_by_method(session.tenant, session.branch, session.opened_at, end)
    pay_in, pay_out = _movement_totals(session)
    cash_sales = pays["cash"]["amount"]
    cash_tips = pays["cash"]["tips"]
    cash_refunds = refunds["cash"]["amount"]
    expenses_cash = _expenses_cash(session)
    expected = _money(
        session.opening_float + cash_sales + cash_tips + pay_in - pay_out - cash_refunds - expenses_cash
    )
    return {
        "opening_float": str(_money(session.opening_float)),
        "cash_sales": str(cash_sales),
        "cash_tips": str(cash_tips),
        "pay_ins": str(pay_in),
        "pay_outs": str(pay_out),
        "cash_refunds": str(cash_refunds),
        "expenses_cash": str(expenses_cash),
        "expected_cash": str(expected),
    }


def build_report(session: CashSession, *, kind: str, end: datetime | None = None) -> dict:
    """X (``kind='x'``, live) or Z (``kind='z'``) report body. Pure read."""
    tenant, branch = session.tenant, session.branch
    end = end or session.closed_at or timezone.now()
    start = session.opened_at
    pays = selectors.payments_by_method(tenant, branch, start, end)
    refunds = selectors.refunds_by_method(tenant, branch, start, end)
    bills = selectors.open_bills(tenant, branch)
    expenses, expense_rows = _session_expenses(session, start, end)
    movements = [
        {
            "kind": m.kind,
            "amount": str(m.amount),
            "reason": m.reason,
            "by": m.created_by.login_name if m.created_by else "",
            "at": m.created_at.isoformat(),
        }
        for m in session.movements.select_related("created_by")
    ]
    return {
        "kind": kind,
        "generated_at": timezone.now().isoformat(),
        "timezone": tenant.timezone or "Asia/Kolkata",
        "currency_code": session.currency_code,
        "shop": {"name": tenant.name, "slug": tenant.slug},
        "branch": {"id": str(branch.id), "code": branch.code, "name": branch.name},
        "session": {
            "id": str(session.id),
            "business_date": session.business_date.isoformat(),
            "terminal_label": session.terminal_label,
            "opened_at": start.isoformat(),
            "opened_by": session.opened_by.login_name if session.opened_by else "",
            "period_end": end.isoformat(),
        },
        "sales": selectors.sales_summary(tenant, branch, start, end),
        "payments": {
            m: {"amount": str(v["amount"]), "tips": str(v["tips"]), "count": v["count"]}
            for m, v in pays.items()
        },
        "payments_total": str(sum((v["amount"] for v in pays.values()), Decimal("0.00"))),
        "refunds": {m: {"amount": str(v["amount"]), "count": v["count"]} for m, v in refunds.items()},
        "refunds_total": str(sum((v["amount"] for v in refunds.values()), Decimal("0.00"))),
        "voids": selectors.voids_summary(tenant, branch, start, end),
        "cash": expected_cash(session, end=end),
        "cash_movements": movements,
        # expenses.md § Day close effect (absent without apps.expenses)
        **({"expenses": expenses, "expense_rows": expense_rows} if expenses else {}),
        "open_bills_count": len(bills),
        "open_bills": bills,
        "open_orders_count": selectors.open_orders_count(tenant, branch),
    }


def variance_needs_approval(variance: Decimal) -> bool:
    return abs(variance) > VARIANCE_APPROVAL_THRESHOLD


def preview_close(session: CashSession, counted_cash: Decimal) -> tuple[Decimal, Decimal]:
    expected = Decimal(expected_cash(session)["expected_cash"])
    counted = _check_amount(counted_cash, field="counted_cash")
    return expected, _money(counted - expected)


def _clean_denominations(raw) -> dict:
    if not raw:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("denominations must be an object like {\"500\": 3}")
    out = {}
    for k, v in raw.items():
        try:
            face = Decimal(str(k))
            n = int(v)
        except Exception:
            raise ValueError("denominations must map note value → count")
        if face <= 0 or n < 0:
            raise ValueError("denominations must be positive")
        if n:
            out[str(k)] = n
    return out


@transaction.atomic
def close_session(
    *,
    tenant: Tenant,
    session: CashSession,
    user: User,
    counted_cash: Decimal,
    denominations: dict | None = None,
    notes: str = "",
    variance_approver: User | None = None,
    force: bool = False,
    force_reason: str = "",
    force_approver: User | None = None,
) -> ZReport:
    """
    Blind close. Caller (view) decides approvals: pass ``variance_approver`` when the
    variance exceeds the threshold, and ``force=True`` + ``force_approver`` (a manager)
    to close while bills are still open. Writes an immutable, numbered Z report.
    """
    if session.tenant_id != tenant.id:
        raise ValueError("Session belongs to another shop")
    session = (
        CashSession.objects.select_for_update(of=("self",))
        .select_related("branch", "tenant", "opened_by")
        .get(pk=session.pk)
    )
    if session.status != CashSession.Status.OPEN:
        raise ValueError("Till session is already closed")

    bills = selectors.open_bills(tenant, session.branch)
    if bills and not force:
        raise OpenBillsError(bills)
    if force:
        force_reason = (force_reason or "").strip()
        if len(force_reason) < 3:
            raise ValueError("force_reason required to close with open bills")
        if force_approver is None:
            raise ValueError("A manager must force-close with open bills")

    now = timezone.now()
    expected = Decimal(expected_cash(session, end=now)["expected_cash"])
    counted = _check_amount(counted_cash, field="counted_cash")
    variance = _money(counted - expected)
    if variance_needs_approval(variance) and variance_approver is None:
        raise VarianceApprovalNeeded()

    session.status = CashSession.Status.CLOSED
    session.closed_by = user
    session.closed_at = now
    session.counted_cash = counted
    session.denominations = _clean_denominations(denominations)
    session.expected_cash = expected
    session.variance = variance
    session.variance_approved_by = variance_approver if variance_needs_approval(variance) else None
    session.force_closed = bool(force and bills)
    session.force_close_reason = force_reason[:255] if force and bills else ""
    if notes:
        session.notes = f"{session.notes}\n{notes}".strip()
    session.save()

    snapshot = build_report(session, kind="z", end=now)
    snapshot["close"] = {
        "closed_at": now.isoformat(),
        "closed_by": user.login_name,
        "counted_cash": str(counted),
        "denominations": session.denominations,
        "expected_cash": str(expected),
        "variance": str(variance),
        "variance_approved_by": variance_approver.login_name if session.variance_approved_by else "",
        "force_closed": session.force_closed,
        "force_close_reason": session.force_close_reason,
        "force_approved_by": force_approver.login_name if session.force_closed and force_approver else "",
        "notes": session.notes,
    }
    # Serialise Z numbering per branch by locking the branch row.
    Branch.objects.select_for_update().filter(pk=session.branch_id).first()
    last = (
        ZReport.objects.filter(tenant=tenant, branch=session.branch).aggregate(m=Max("number"))["m"]
        or 0
    )
    snapshot["number"] = last + 1
    return ZReport.objects.create(
        tenant=tenant,
        session=session,
        branch=session.branch,
        number=last + 1,
        business_date=session.business_date,
        snapshot=snapshot,
        created_by=user,
    )
