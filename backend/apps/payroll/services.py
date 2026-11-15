"""Payroll — docs/v2/types/payroll.md.

Every query is tenant-scoped. Money is ``Decimal`` (2 places, the shop's ``currency_code``);
``to_pay`` is rounded to whole currency units, half up. Salary payments are Expenses-book
salary entries made through ``apps.expenses.services.create_expense`` (works with the Expenses
module off), so Day close, vouchers and the Expenses salary sheet see each payment once.
"""
from __future__ import annotations

import calendar
import csv
import io
import uuid
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.core.models import Branch, Tenant, User
from apps.expenses import services as exp
from apps.expenses.models import Expense, ExpenseType, StaffSalary
from apps.payroll.models import PayAdjustment, PayRate, PayrollMonth

TWO = Decimal("0.01")
ONE = Decimal("1")
HALF = Decimal("0.5")
MAX_RATE = Decimal("9999999.99")
RATE_MONTHS_BACK, RATE_MONTHS_AHEAD = 12, 1
SHEET_MONTHS = 24
NOTE_MIN, NOTE_MAX = 3, 120
REASON_MIN, REASON_MAX = 3, 200
PAY_NOTE_MAX = 180  # "Advance · " + note fits Expense.note (200)
ATTENDANCE_MODULES = ("staff.shifts", "hr.biometric")
PAY_TYPES = tuple(PayRate.PayType.values)
ADVANCE = "Advance"


class PayrollError(Exception):
    """A refusal the view turns into the error envelope."""

    def __init__(self, message: str, *, code: str = "validation_error", field: str | None = None,
                 http: int = 400):
        super().__init__(message)
        self.code = code
        self.field = field
        self.http = http


def _invalid(field: str, message: str) -> PayrollError:
    return PayrollError(message, field=field)


# --- small helpers ------------------------------------------------------------------------------

def money(value) -> Decimal:
    return Decimal(value or 0).quantize(TWO, rounding=ROUND_HALF_UP)


def whole(value) -> Decimal:
    """Whole currency units, half up, shown with 2 places ("11000.00")."""
    return Decimal(value or 0).quantize(ONE, rounding=ROUND_HALF_UP).quantize(TWO)


def _s(value) -> str:
    return str(money(value))


def shop_today(tenant: Tenant) -> date:
    return exp.shop_today(tenant)


def add_months(d: date, n: int) -> date:
    """Same day ``n`` months later (clamped to the month's last day)."""
    idx = d.year * 12 + (d.month - 1) + n
    y, m = idx // 12, idx % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def month_end(month: date) -> date:
    return month.replace(day=calendar.monthrange(month.year, month.month)[1])


def month_text(month: date) -> str:
    return month.strftime("%Y-%m")


def month_label(month: date) -> str:
    return month.strftime("%b %Y")


def parse_month(raw, *, field: str = "month") -> date:
    try:
        y, m = str(raw).strip().split("-")
        if len(y) != 4:
            raise ValueError
        return date(int(y), int(m), 1)
    except (TypeError, ValueError):
        raise _invalid(field, f"{field} must look like 2026-11")


def sheet_month(tenant: Tenant, raw) -> date:
    this_month = shop_today(tenant).replace(day=1)
    if raw in (None, ""):
        return this_month
    month = parse_month(raw)
    if not add_months(this_month, -SHEET_MONTHS) <= month <= add_months(this_month, SHEET_MONTHS):
        raise _invalid("month", f"month can be up to {SHEET_MONTHS} months back or ahead")
    return month


def clean_money(raw, *, field: str = "amount", allow_zero: bool, max_value: Decimal) -> Decimal:
    if isinstance(raw, bool) or raw is None or str(raw).strip() == "":
        raise _invalid(field, f"{field} is required")
    try:
        value = Decimal(str(raw).strip())
    except (InvalidOperation, ValueError):
        raise _invalid(field, f"{field} must be a number")
    if not value.is_finite():
        raise _invalid(field, f"{field} must be a number")
    if value != value.quantize(TWO):
        raise _invalid(field, f"{field} can have at most 2 decimals")
    if value < 0 or (value == 0 and not allow_zero):
        raise _invalid(field, f"{field} can't be below 0" if allow_zero else f"{field} must be more than 0")
    if value > max_value:
        raise _invalid(field, f"{field} can be at most {max_value}")
    return value.quantize(TWO)


def attendance_on(tenant: Tenant) -> bool:
    return any(tenant.has_feature(k) for k in ATTENDANCE_MODULES)


def payroll_staff_qs(tenant: Tenant):
    """Everyone who can be on payroll: the shop's people except the owner."""
    return User.objects.filter(tenant=tenant).exclude(role=User.Role.OWNER)


def find_staff(tenant: Tenant, raw, *, field: str = "staff_id") -> User:
    if raw in (None, ""):
        raise _invalid(field, "Pick a staff member")
    try:
        staff_id = uuid.UUID(str(raw))
    except (TypeError, ValueError, AttributeError):
        raise _invalid(field, "Staff member not found")
    user = User.objects.filter(tenant=tenant, pk=staff_id).first()
    if user is None:
        raise _invalid(field, "Staff member not found")
    if user.role == User.Role.OWNER:
        raise _invalid(field, "The owner is not on payroll")
    return user


# --- payloads -------------------------------------------------------------------------------------

def staff_payload(user: User) -> dict:
    return {
        "id": str(user.id),
        "name": exp.display_name(user),
        "job_title": user.job_title,
        "can_sign_in": user.can_sign_in,
        "role": user.role,
        "is_active": user.is_active,
    }


def rate_payload(rate: PayRate) -> dict:
    return {
        "id": str(rate.id),
        "pay_type": rate.pay_type,
        "amount": _s(rate.amount),
        "effective_from": rate.effective_from.isoformat(),
        "created_at": rate.created_at.isoformat(),
        "created_by": exp.display_name(rate.created_by) if rate.created_by_id else "",
    }


def adjustment_payload(a: PayAdjustment) -> dict:
    return {
        "id": str(a.id),
        "kind": a.kind,
        "amount": _s(a.amount),
        "note": a.note,
        "created_at": a.created_at.isoformat(),
    }


def payment_payload(tenant: Tenant, e: Expense) -> dict:
    return {
        "id": str(e.id),
        "number": e.number,
        "date": exp.local_date(tenant, e.created_at).isoformat(),
        "amount": _s(e.amount),
        "method": e.method,
        "note": e.note,
        "is_advance": (e.note or "").startswith(ADVANCE),
    }


# --- rates -----------------------------------------------------------------------------------------

def _rates_by_user(tenant: Tenant, user_ids) -> dict:
    out: dict = {}
    for r in (
        PayRate.objects.for_tenant(tenant)
        .filter(user_id__in=list(user_ids))
        .select_related("created_by")
        .order_by("effective_from")
    ):
        out.setdefault(r.user_id, []).append(r)
    return out


def rate_on(rates: list[PayRate], day: date) -> PayRate | None:
    """Latest rate with ``effective_from <= day`` (``rates`` oldest first)."""
    found = None
    for r in rates:
        if r.effective_from <= day:
            found = r
        else:
            break
    return found


def list_staff(tenant: Tenant) -> dict:
    today = shop_today(tenant)
    users = list(payroll_staff_qs(tenant).filter(is_active=True))
    rates = _rates_by_user(tenant, [u.id for u in users])
    legacy = {s.user_id: s.monthly_amount for s in StaffSalary.objects.for_tenant(tenant)}
    rows = []
    for u in users:
        mine = rates.get(u.id, [])
        current = rate_on(mine, today)
        rows.append(
            {
                "staff": staff_payload(u),
                "current": rate_payload(current) if current else None,
                "legacy_monthly": _s(legacy[u.id]) if u.id in legacy and not mine else None,
                "history": [rate_payload(r) for r in reversed(mine)],
            }
        )
    rows.sort(key=lambda r: r["staff"]["name"].lower())
    return {"currency_code": tenant.currency_code or "INR", "today": today.isoformat(), "rows": rows}


def mirror_salary(tenant: Tenant, user: User, actor: User | None) -> None:
    """Keep Expenses › Salary sheet in step: monthly current rate → ``StaffSalary``; daily /
    hourly or no current rate → no ``StaffSalary`` row (payroll.md § Legacy)."""
    current = rate_on(list(PayRate.objects.for_tenant(tenant).filter(user=user).order_by("effective_from")),
                      shop_today(tenant))
    row = StaffSalary.objects.for_tenant(tenant).select_for_update().filter(user=user).first()
    if current is None or current.pay_type != PayRate.PayType.MONTHLY:
        if row is not None:
            row.delete()
        return
    if row is None:
        StaffSalary.objects.create(
            tenant=tenant, user=user, monthly_amount=current.amount,
            currency_code=(tenant.currency_code or "INR")[:3], updated_by=actor,
        )
    elif row.monthly_amount != current.amount:
        row.monthly_amount = current.amount
        row.updated_by = actor
        row.save(update_fields=["monthly_amount", "updated_by", "updated_at"])


@transaction.atomic
def set_rate(tenant: Tenant, actor: User, data: dict) -> tuple[PayRate, bool, dict | None]:
    """Save a rate; ``(rate, created, before)``. The same date replaces that rate."""
    user = find_staff(tenant, data.get("staff_id"))
    pay_type = str(data.get("pay_type") or "").strip().lower()
    if pay_type not in PAY_TYPES:
        raise _invalid("pay_type", "pay_type must be monthly, daily or hourly")
    amount = clean_money(data.get("amount"), allow_zero=True, max_value=MAX_RATE)
    today = shop_today(tenant)
    raw_from = data.get("effective_from")
    if raw_from in (None, ""):
        effective = today.replace(day=1)
    else:
        try:
            effective = date.fromisoformat(str(raw_from).strip())
        except ValueError:
            raise _invalid("effective_from", "effective_from must be a date like 2026-11-01")
    if effective < add_months(today, -RATE_MONTHS_BACK):
        raise _invalid("effective_from", f"effective_from can be at most {RATE_MONTHS_BACK} months back")
    if effective > add_months(today, RATE_MONTHS_AHEAD):
        raise _invalid("effective_from", f"effective_from can be at most {RATE_MONTHS_AHEAD} month ahead")

    # Lock the person's rates so two saves can't cross.
    existing = list(
        PayRate.objects.for_tenant(tenant).select_for_update().filter(user=user).order_by("effective_from")
    )
    previous = rate_on(existing, effective)
    before = (
        {"pay_type": previous.pay_type, "amount": _s(previous.amount),
         "effective_from": previous.effective_from.isoformat()}
        if previous
        else None
    )
    same_day = next((r for r in existing if r.effective_from == effective), None)
    currency = (tenant.currency_code or "INR")[:3]
    if same_day is not None:
        same_day.pay_type = pay_type
        same_day.amount = amount
        same_day.currency_code = currency
        same_day.created_by = actor
        same_day.save(update_fields=["pay_type", "amount", "currency_code", "created_by", "updated_at"])
        rate, created = same_day, False
    else:
        try:
            with transaction.atomic():
                rate = PayRate.objects.create(
                    tenant=tenant, user=user, pay_type=pay_type, amount=amount,
                    currency_code=currency, effective_from=effective, created_by=actor,
                )
        except IntegrityError:
            raise PayrollError("A rate for this date was just saved; try again", code="conflict", http=409)
        created = True
    mirror_salary(tenant, user, actor)
    return rate, created, before


@transaction.atomic
def delete_rate(tenant: Tenant, actor: User, rate_id) -> PayRate:
    rate = PayRate.objects.for_tenant(tenant).select_related("user").filter(pk=rate_id).first()
    if rate is None:
        raise PayrollError("Pay rate not found", code="not_found", http=404)
    user = rate.user
    snapshot = PayRate(
        id=rate.id, tenant=tenant, user=user, pay_type=rate.pay_type, amount=rate.amount,
        effective_from=rate.effective_from,
    )
    rate.delete()
    mirror_salary(tenant, user, actor)
    return snapshot


# --- the month --------------------------------------------------------------------------------------

def _hours_text(seconds: Decimal) -> str:
    return str((seconds / Decimal(3600)).quantize(TWO, rounding=ROUND_HALF_UP))


def _number_text(value: Decimal) -> str:
    """"26" for whole numbers, "2.5" otherwise."""
    value = Decimal(value)
    if value == value.to_integral_value():
        return str(int(value))
    return str(value.normalize())


def _attendance_days(tenant: Tenant, month: date, today: date, user_ids: set) -> dict:
    """``{user_id: {date: day}}`` from the attendance report, up to the shop's today."""
    from apps.core.shift_report import build_report

    last = min(month_end(month), today)
    if last < month or not user_ids:
        return {}
    report = build_report(tenant=tenant, date_from=month, date_to=last, today=today)
    out: dict = {}
    for row in report["staff"]:
        try:
            uid = uuid.UUID(row["user_id"])
        except ValueError:
            continue
        if uid in user_ids:
            out[uid] = {date.fromisoformat(k): v for k, v in row["days"].items()}
    return out


def _compute(
    *,
    month: date,
    today: date,
    rates: list[PayRate],
    legacy: Decimal | None,
    days_info: dict | None,
    att_on: bool,
) -> dict:
    """earned / basis / pay for one person (payroll.md § How a month is worked out)."""
    first, last = month, month_end(month)
    dim = Decimal(last.day)
    earned = Decimal("0")
    full_days = half_days = monthly_days = 0
    seconds = Decimal("0")
    used: list = []
    needs = False
    legacy_rate = None
    if not rates and legacy is not None:
        legacy_rate = PayRate(pay_type=PayRate.PayType.MONTHLY, amount=legacy, effective_from=None)

    d = first
    while d <= last:
        rate = rate_on(rates, d) if rates else legacy_rate
        if rate is not None:
            key = rate.id if rates else "legacy"
            if key not in used:
                used.append(key)
            if rate.pay_type == PayRate.PayType.MONTHLY:
                earned += rate.amount / dim
                monthly_days += 1
            elif not att_on:
                needs = True
            elif d <= today:
                info = (days_info or {}).get(d)
                status = info["status"] if info else ""
                if rate.pay_type == PayRate.PayType.DAILY:
                    if status in ("present", "still_in"):
                        earned += rate.amount
                        full_days += 1
                    elif status == "half_day":
                        earned += rate.amount * HALF
                        half_days += 1
                else:  # hourly
                    worked = Decimal(int(info["worked_seconds"])) if info else Decimal("0")
                    if worked > 0:
                        # Hours shown and paid to 2 places, as on the sheet.
                        hours = (worked / Decimal(3600)).quantize(TWO, rounding=ROUND_HALF_UP)
                        earned += hours * rate.amount
                        seconds += worked
                        if status in ("present", "still_in", "half_day"):
                            full_days += 1
        d += timedelta(days=1)

    pay_rate = rate_on(rates, last) if rates else legacy_rate
    pay = (
        {
            "pay_type": pay_rate.pay_type,
            "amount": _s(pay_rate.amount),
            "effective_from": pay_rate.effective_from.isoformat() if pay_rate.effective_from else None,
        }
        if pay_rate is not None
        else None
    )
    return {
        "pay": pay,
        "rate_changed_in_month": len(used) > 1,
        "basis": {
            "days": _number_text(monthly_days + full_days),
            "half_days": _number_text(half_days),
            "hours": _hours_text(seconds),
        },
        "needs_attendance": needs,
        "earned": _s(earned),
    }


def get_lock(tenant: Tenant, month: date) -> PayrollMonth | None:
    return PayrollMonth.objects.for_tenant(tenant).select_related("locked_by").filter(month=month).first()


def build_sheet(tenant: Tenant, month: date, *, only_user: User | None = None, live: bool = False) -> dict:
    """The salary sheet (payroll.md § SheetRow). ``live`` ignores the lock's snapshot (used to
    take the snapshot)."""
    today = shop_today(tenant)
    first, last = month, month_end(month)
    lock = None if live else get_lock(tenant, month)
    snapshot = (lock.snapshot or {}).get("rows", {}) if lock else {}

    salary_qs = Expense.objects.for_tenant(tenant).filter(
        is_salary=True, status=Expense.Status.ACTIVE, salary_month=month, staff__isnull=False
    )
    adj_qs = PayAdjustment.objects.for_tenant(tenant).filter(month=month)
    if only_user is not None:
        salary_qs = salary_qs.filter(staff=only_user)
        adj_qs = adj_qs.filter(user=only_user)
    payments: dict = {}
    for e in salary_qs.order_by("created_at", "number"):
        payments.setdefault(e.staff_id, []).append(e)
    adjustments: dict = {}
    for a in adj_qs.order_by("created_at"):
        adjustments.setdefault(a.user_id, []).append(a)

    if only_user is not None:
        users = [only_user]
    else:
        rated_in_month = PayRate.objects.for_tenant(tenant).filter(
            effective_from__gte=first, effective_from__lte=last
        ).values_list("user_id", flat=True)
        snap_ids = []
        for raw in snapshot:
            try:
                snap_ids.append(uuid.UUID(raw))
            except ValueError:
                pass
        users = list(
            payroll_staff_qs(tenant).filter(
                Q(is_active=True)
                | Q(pk__in=list(payments))
                | Q(pk__in=list(adjustments))
                | Q(pk__in=list(rated_in_month))
                | Q(pk__in=snap_ids)
            )
        )
    user_ids = {u.id for u in users}
    rates = _rates_by_user(tenant, user_ids)
    legacy = {s.user_id: s.monthly_amount for s in StaffSalary.objects.for_tenant(tenant).filter(user_id__in=user_ids)}
    att_on = attendance_on(tenant)
    need_att = att_on and any(
        r.pay_type != PayRate.PayType.MONTHLY and r.effective_from <= last
        for mine in rates.values()
        for r in mine
    )
    att = _attendance_days(tenant, month, today, user_ids) if need_att else {}

    rows = []
    totals = {k: Decimal("0") for k in ("earned", "bonus", "deductions", "paid", "to_pay")}
    for u in users:
        snap = snapshot.get(str(u.id))
        if snap is not None:
            calc = {k: snap[k] for k in ("pay", "rate_changed_in_month", "basis", "needs_attendance", "earned")}
            bonus = Decimal(snap["bonus"])
            deductions = Decimal(snap["deductions"])
        else:
            calc = _compute(
                month=month, today=today, rates=rates.get(u.id, []), legacy=legacy.get(u.id),
                days_info=att.get(u.id), att_on=att_on,
            )
            mine = adjustments.get(u.id, [])
            bonus = sum((a.amount for a in mine if a.kind == PayAdjustment.Kind.BONUS), Decimal("0"))
            deductions = sum((a.amount for a in mine if a.kind == PayAdjustment.Kind.DEDUCTION), Decimal("0"))
        paid = sum((e.amount for e in payments.get(u.id, [])), Decimal("0"))
        earned = Decimal(calc["earned"])
        to_pay = whole(earned + bonus - deductions - paid)
        rows.append(
            {
                "staff": staff_payload(u),
                **calc,
                "bonus": _s(bonus),
                "deductions": _s(deductions),
                "paid": _s(paid),
                "to_pay": str(to_pay),
                "adjustments": [adjustment_payload(a) for a in adjustments.get(u.id, [])],
                "payments": [payment_payload(tenant, e) for e in payments.get(u.id, [])],
            }
        )
        totals["earned"] += earned
        totals["bonus"] += bonus
        totals["deductions"] += deductions
        totals["paid"] += paid
        totals["to_pay"] += to_pay
    rows.sort(key=lambda r: r["staff"]["name"].lower())
    return {
        "month": month_text(month),
        "month_label": month_label(month),
        "currency_code": tenant.currency_code or "INR",
        "locked": lock is not None,
        "locked_at": lock.locked_at.isoformat() if lock else None,
        "locked_by": exp.display_name(lock.locked_by) if lock and lock.locked_by_id else None,
        "attendance_on": att_on,
        "rows": rows,
        "totals": {k: _s(v) for k, v in totals.items()},
    }


def sheet_row(tenant: Tenant, user: User, month: date) -> dict:
    return build_sheet(tenant, month, only_user=user)["rows"][0]


# --- adjustments ------------------------------------------------------------------------------------

def _refuse_locked(tenant: Tenant, month: date) -> None:
    if PayrollMonth.objects.for_tenant(tenant).filter(month=month).exists():
        raise PayrollError(
            f"{month_label(month)} is locked. Unlock it to change bonus or cut.",
            code="month_locked", http=409,
        )


@transaction.atomic
def add_adjustment(tenant: Tenant, actor: User, data: dict) -> PayAdjustment:
    user = find_staff(tenant, data.get("staff_id"))
    if data.get("month") in (None, ""):
        raise _invalid("month", "month is required")
    month = sheet_month(tenant, data.get("month"))
    kind = str(data.get("kind") or "").strip().lower()
    if kind not in PayAdjustment.Kind.values:
        raise _invalid("kind", "kind must be bonus or deduction")
    amount = clean_money(data.get("amount"), allow_zero=False, max_value=exp.MAX_AMOUNT)
    note = " ".join(str(data.get("note") or "").split())
    if not NOTE_MIN <= len(note) <= NOTE_MAX:
        raise _invalid("note", f"Give a reason ({NOTE_MIN} to {NOTE_MAX} characters)")
    _refuse_locked(tenant, month)
    return PayAdjustment.objects.create(
        tenant=tenant, user=user, month=month, kind=kind, amount=amount, note=note, created_by=actor
    )


@transaction.atomic
def delete_adjustment(tenant: Tenant, adjustment_id) -> PayAdjustment:
    adj = (
        PayAdjustment.objects.for_tenant(tenant).select_for_update().select_related("user")
        .filter(pk=adjustment_id).first()
    )
    if adj is None:
        raise PayrollError("Bonus / cut not found", code="not_found", http=404)
    _refuse_locked(tenant, adj.month)
    gone = PayAdjustment(
        id=adj.id, tenant=tenant, user=adj.user, month=adj.month, kind=adj.kind, amount=adj.amount,
        note=adj.note,
    )
    adj.delete()
    return gone


# --- pay ----------------------------------------------------------------------------------------------

def salary_type(tenant: Tenant) -> ExpenseType:
    exp.ensure_default_types(tenant)
    etype = ExpenseType.objects.for_tenant(tenant).filter(is_salary=True).first()
    if etype is None:  # pragma: no cover - ensure_default_types always makes one
        raise PayrollError("No salary expense type in this shop", code="no_salary_type", http=409)
    if not etype.is_active:
        raise PayrollError(
            "The Salary expense type is hidden. Turn it on in Expenses › Types first.",
            code="salary_type_hidden", http=409,
        )
    return etype


def pay(tenant: Tenant, branch: Branch | None, actor: User, data: dict) -> tuple[Expense, bool, date]:
    """Book the salary entry in the Expenses book (payroll.md § pay). ``(expense, created,
    month)``."""
    user = find_staff(tenant, data.get("staff_id"))
    raw_month = data.get("month")
    if raw_month in (None, ""):
        raise _invalid("month", "month is required")
    month = parse_month(raw_month)
    kind = str(data.get("kind") or "salary").strip().lower()
    if kind not in ("advance", "salary"):
        raise _invalid("kind", "kind must be advance or salary")
    note = " ".join(str(data.get("note") or "").split())
    if len(note) > PAY_NOTE_MAX:
        raise _invalid("note", f"note can be at most {PAY_NOTE_MAX} characters")
    if kind == "advance":
        note = f"{ADVANCE} · {note}" if note else ADVANCE
    elif note.startswith(ADVANCE):
        # Only an advance reads as one (is_advance = note starts with "Advance").
        note = f"Salary · {note}"
    viewer = exp.Viewer(user=actor, manage=True, salary=True)
    try:
        expense, created = exp.create_expense(
            tenant=tenant,
            branch=branch,
            viewer=viewer,
            data={
                "expense_type_id": str(salary_type(tenant).id),
                "amount": data.get("amount"),
                "method": data.get("method"),
                "note": note,
                "staff_id": str(user.id),
                "salary_month": month_text(month),
                "client_uuid": data.get("client_uuid"),
            },
        )
    except exp.ExpenseError as exc:
        raise PayrollError(str(exc), code=exc.code, field=exc.field, http=exc.http)
    return expense, created, expense.salary_month or month


# --- lock / unlock -------------------------------------------------------------------------------------

def _snapshot(sheet: dict) -> dict:
    keep = ("pay", "rate_changed_in_month", "basis", "needs_attendance", "earned", "bonus", "deductions")
    return {"rows": {r["staff"]["id"]: {k: r[k] for k in keep} for r in sheet["rows"]}}


@transaction.atomic
def lock_month(tenant: Tenant, actor: User, month: date) -> dict:
    if PayrollMonth.objects.for_tenant(tenant).select_for_update().filter(month=month).exists():
        raise PayrollError(f"{month_label(month)} is already locked", code="month_locked", http=409)
    live = build_sheet(tenant, month, live=True)
    try:
        with transaction.atomic():
            PayrollMonth.objects.create(
                tenant=tenant, month=month, locked_by=actor, locked_at=timezone.now(), snapshot=_snapshot(live)
            )
    except IntegrityError:
        raise PayrollError(f"{month_label(month)} is already locked", code="month_locked", http=409)
    return build_sheet(tenant, month)


@transaction.atomic
def unlock_month(tenant: Tenant, month: date, reason) -> tuple[dict, str]:
    reason = " ".join(str(reason or "").split())
    if not REASON_MIN <= len(reason) <= REASON_MAX:
        raise _invalid("reason", f"Give a reason ({REASON_MIN} to {REASON_MAX} characters)")
    row = PayrollMonth.objects.for_tenant(tenant).select_for_update().filter(month=month).first()
    if row is None:
        raise PayrollError(f"{month_label(month)} is not locked", code="month_not_locked", http=409)
    row.delete()
    return build_sheet(tenant, month), reason


# --- payslip / CSV ---------------------------------------------------------------------------------------

def payslip(tenant: Tenant, branch: Branch | None, user: User, month: date) -> dict:
    sheet = build_sheet(tenant, month, only_user=user)
    row = sheet["rows"][0]
    address = ""
    if branch is not None:
        address = exp._shop_address(tenant, branch)
    return {
        "shop_name": tenant.name,
        "address": address,
        "month": sheet["month"],
        "month_label": sheet["month_label"],
        "currency_code": sheet["currency_code"],
        "staff": row["staff"],
        "pay": row["pay"],
        "basis": row["basis"],
        "needs_attendance": row["needs_attendance"],
        "earned": row["earned"],
        "bonus": row["bonus"],
        "deductions": row["deductions"],
        "paid": row["paid"],
        "to_pay": row["to_pay"],
        "locked": sheet["locked"],
        "adjustments": row["adjustments"],
        "payments": row["payments"],
        "printed_at": exp.local_text(tenant, timezone.now()),
    }


CSV_HEADER = ["Staff", "Job", "Pay type", "Rate", "Days", "Half days", "Hours", "Earned", "Bonus", "Cut",
              "Paid", "To pay"]


def sheet_csv(sheet: dict) -> bytes:
    from apps.core.shift_report import csv_cell

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(CSV_HEADER)
    for r in sheet["rows"]:
        pay_ = r["pay"] or {}
        # Names / jobs are typed text (CSV injection guard); numbers are ours and may be
        # negative ("paid ahead"), so they stay plain.
        writer.writerow(
            [
                csv_cell(r["staff"]["name"]),
                csv_cell(r["staff"]["job_title"]),
                *(
                    (pay_.get("pay_type") or "").capitalize(),
                    pay_.get("amount") or "",
                    r["basis"]["days"],
                    r["basis"]["half_days"],
                    r["basis"]["hours"],
                    r["earned"],
                    r["bonus"],
                    r["deductions"],
                    r["paid"],
                    r["to_pay"],
                ),
            ]
        )
    t = sheet["totals"]
    writer.writerow(["Total", "", "", "", "", "", "", t["earned"], t["bonus"], t["deductions"], t["paid"],
                     t["to_pay"]])
    return ("﻿" + buf.getvalue()).encode("utf-8")
