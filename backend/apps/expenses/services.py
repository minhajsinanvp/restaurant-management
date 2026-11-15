"""Expenses book — docs/v2/types/expenses.md.

Every query here is tenant-scoped (``for_tenant``). Money is ``Decimal`` with 2 places and the
shop's ``currency_code``. Entries are never deleted: ``cancel_expense`` marks them cancelled.
Cash entries link to the branch's open till (Day close) inside the same transaction, with the
till row locked, so a close and a save never cross.
"""
from __future__ import annotations

import csv
import io
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from django.db import IntegrityError, transaction
from django.db.models import Count, Max, Q, QuerySet, Sum
from django.db.models.functions import Coalesce, Lower
from django.utils import timezone

from apps.core import business_day
from apps.core.models import Branch, Tenant, User
from apps.core.roles import Cap, user_has
from apps.core.running_numbers import next_running_number
from apps.expenses.models import Expense, ExpenseSettings, ExpenseType, StaffSalary

MAX_AMOUNT = Decimal("1000000.00")
TWO = Decimal("0.01")
NUMBER_KEY = "V"
CASHIER_DAYS = 2  # today + yesterday (expenses.md § Who may do what)
MAX_RANGE_DAYS = 93
NAME_MAX = 40
PAID_TO_MAX = 80
NOTE_MAX = 200
REASON_MIN, REASON_MAX = 3, 200
SALARY_MONTHS_BACK, SALARY_MONTHS_AHEAD = 12, 1
LIST_CAP = 500
SUGGESTIONS_MAX = 20
DAY_CLOSE_MODULE = "billing.day_close"

#: (sort, name, Malayalam name, is_salary) — seeded once per shop.
DEFAULT_TYPES: tuple[tuple[int, str, str, bool], ...] = (
    (10, "Chicken", "ചിക്കൻ", False),
    (20, "Beef", "ബീഫ്", False),
    (30, "Rice", "അരി", False),
    (40, "Vegetables", "പച്ചക്കറി", False),
    (50, "Oil", "ഓയിൽ", False),
    (60, "Firewood", "വിറക്", False),
    (70, "Gas", "ഗ്യാസ്", False),
    (80, "Salary", "ശമ്പളം", True),
)


class ExpenseError(Exception):
    """A refusal the view turns into the error envelope."""

    def __init__(self, message: str, *, code: str = "validation_error", field: str | None = None,
                 http: int = 400):
        super().__init__(message)
        self.code = code
        self.field = field
        self.http = http


def _invalid(field: str, message: str) -> ExpenseError:
    return ExpenseError(message, field=field)


# --- small helpers ------------------------------------------------------------------------

def shop_tz(tenant: Tenant) -> ZoneInfo:
    return ZoneInfo(tenant.timezone or "Asia/Kolkata")


def shop_today(tenant: Tenant) -> date:
    """Today's business day (business-day.md): at 00:30 it is still last night."""
    return business_day.business_today(tenant)


def local_text(tenant: Tenant, dt: datetime | None) -> str:
    return dt.astimezone(shop_tz(tenant)).strftime("%d-%m-%Y %H:%M") if dt else ""


def local_date(tenant: Tenant, dt: datetime) -> date:
    """The business day ``dt`` belongs to (a 00:30 gas payment counts for the night before)."""
    return business_day.business_date_for(tenant, dt)


def day_bounds(tenant: Tenant, start: date, end: date) -> tuple[datetime, datetime]:
    return business_day.day_bounds(tenant, start, end)


def money(value) -> Decimal:
    return Decimal(value or 0).quantize(TWO, rounding=ROUND_HALF_UP)


def clean_amount(raw, *, field: str = "amount", allow_zero: bool = False) -> Decimal:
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
        raise _invalid(field, f"{field} must be more than 0" if not allow_zero else f"{field} can't be below 0")
    if value > MAX_AMOUNT:
        raise _invalid(field, f"{field} can be at most {MAX_AMOUNT}")
    return value.quantize(TWO)


def _text(raw, *, field: str, max_len: int) -> str:
    value = "" if raw is None else str(raw).strip()
    if len(value) > max_len:
        raise _invalid(field, f"{field} can be at most {max_len} characters")
    return value


def parse_month(raw, *, field: str = "month") -> date:
    try:
        y, m = str(raw).strip().split("-")
        return date(int(y), int(m), 1)
    except (TypeError, ValueError):
        raise _invalid(field, f"{field} must look like 2026-11")


def month_text(d: date | None) -> str:
    return d.strftime("%Y-%m") if d else ""


def _add_months(d: date, n: int) -> date:
    idx = d.year * 12 + (d.month - 1) + n
    return date(idx // 12, idx % 12 + 1, 1)


def parse_date(raw, field: str) -> date | None:
    if raw is None or str(raw).strip() == "":
        return None
    try:
        return date.fromisoformat(str(raw).strip())
    except ValueError:
        raise _invalid(field, f"{field} must be a date like 2026-11-16")


def resolve_range(tenant: Tenant, raw_from, raw_to) -> tuple[date, date]:
    today = shop_today(tenant)
    start = parse_date(raw_from, "from")
    end = parse_date(raw_to, "to")
    if start is None:
        start = end or today
    if end is None:
        end = max(start, today)  # "from" alone = from that day up to today
    if start > end:
        raise _invalid("from", "from must be on or before to")
    if (end - start).days + 1 > MAX_RANGE_DAYS:
        raise _invalid("to", f"Pick at most {MAX_RANGE_DAYS} days")
    return start, end


# --- who ---------------------------------------------------------------------------------

@dataclass(frozen=True)
class Viewer:
    user: User
    manage: bool
    salary: bool

    @classmethod
    def of(cls, user: User) -> "Viewer":
        return cls(
            user=user,
            manage=user_has(user, Cap.EXPENSES_MANAGE),
            salary=user_has(user, Cap.EXPENSES_SALARY),
        )


def cashier_window(tenant: Tenant) -> tuple[date, date]:
    today = shop_today(tenant)
    return today - timedelta(days=CASHIER_DAYS - 1), today


def visible(tenant: Tenant, viewer: Viewer, branch: Branch | None) -> QuerySet:
    """Entries ``viewer`` may see: salary only with the salary cap; without ``manage`` only
    the request branch and the cashier window."""
    qs = Expense.objects.for_tenant(tenant)
    if not viewer.salary:
        qs = qs.filter(is_salary=False)
    if not viewer.manage:
        start, end = day_bounds(tenant, *cashier_window(tenant))
        qs = qs.filter(created_at__gte=start, created_at__lte=end)
        qs = qs.filter(branch=branch) if branch is not None else qs.none()
    return qs


def get_visible(tenant: Tenant, viewer: Viewer, branch: Branch | None, expense_id) -> Expense:
    obj = (
        visible(tenant, viewer, branch)
        .select_related("branch", "created_by", "cancelled_by", "staff", "cash_session")
        .filter(pk=expense_id)
        .first()
    )
    if obj is None:
        raise ExpenseError("Expense not found", code="not_found", http=404)
    return obj


def cancel_refusal(expense: Expense, viewer: Viewer) -> str | None:
    """Why ``viewer`` can't cancel ``expense`` (None = can). Visibility is checked first."""
    if expense.status == Expense.Status.CANCELLED:
        return "already_cancelled"
    if expense.is_salary and not viewer.salary:
        return "cancel_forbidden"
    if viewer.manage:
        return None
    if expense.created_by_id != viewer.user.pk:
        return "cancel_forbidden"
    session = expense.cash_session
    if session is not None and session.status != "open":
        return "cancel_forbidden"
    return None


# --- settings and types -------------------------------------------------------------------

def get_settings(tenant: Tenant, *, lock: bool = False) -> ExpenseSettings:
    qs = ExpenseSettings.objects.filter(tenant=tenant)
    if lock:
        qs = qs.select_for_update()
    row = qs.first()
    if row is not None:
        return row
    try:
        with transaction.atomic():
            ExpenseSettings.objects.create(tenant=tenant)
    except IntegrityError:
        pass
    return qs.get()


@transaction.atomic
def ensure_default_types(tenant: Tenant) -> None:
    """Create the default list once per shop (names already there are skipped)."""
    settings_row = get_settings(tenant, lock=True)
    if settings_row.types_seeded:
        return
    have = {n.lower() for n in ExpenseType.objects.for_tenant(tenant).values_list("name", flat=True)}
    has_salary = ExpenseType.objects.for_tenant(tenant).filter(is_salary=True).exists()
    for sort, name, name_ml, is_salary in DEFAULT_TYPES:
        if name.lower() in have or (is_salary and has_salary):
            continue
        ExpenseType.objects.create(
            tenant=tenant, name=name, name_ml=name_ml, is_salary=is_salary, sort_order=sort
        )
    settings_row.types_seeded = True
    settings_row.save(update_fields=["types_seeded", "updated_at"])


def list_types(tenant: Tenant, viewer: Viewer, *, include_inactive: bool) -> QuerySet:
    ensure_default_types(tenant)
    qs = ExpenseType.objects.for_tenant(tenant)
    if not (include_inactive and viewer.manage):
        qs = qs.filter(is_active=True)
    if not viewer.salary:
        qs = qs.filter(is_salary=False)
    return qs.order_by("sort_order", "name")


def _name_taken(tenant: Tenant, name: str, *, exclude_pk=None) -> bool:
    qs = ExpenseType.objects.for_tenant(tenant).annotate(lname=Lower("name")).filter(lname=name.lower())
    if exclude_pk is not None:
        qs = qs.exclude(pk=exclude_pk)
    return qs.exists()


def _clean_sort(raw) -> int:
    if isinstance(raw, bool):
        raise _invalid("sort_order", "sort_order must be a whole number from 0 to 9999")
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise _invalid("sort_order", "sort_order must be a whole number from 0 to 9999")
    if not 0 <= value <= 9999:
        raise _invalid("sort_order", "sort_order must be a whole number from 0 to 9999")
    return value


def type_payload(t: ExpenseType) -> dict:
    return {
        "id": str(t.id),
        "name": t.name,
        "name_ml": t.name_ml,
        "is_salary": t.is_salary,
        "is_active": t.is_active,
        "sort_order": t.sort_order,
    }


@transaction.atomic
def create_type(tenant: Tenant, *, data: dict) -> ExpenseType:
    ensure_default_types(tenant)
    name = _text(data.get("name"), field="name", max_len=NAME_MAX)
    if not name:
        raise _invalid("name", "name is required")
    name_ml = _text(data.get("name_ml"), field="name_ml", max_len=NAME_MAX)
    if _name_taken(tenant, name):
        raise ExpenseError("A type with this name already exists", code="type_exists", field="name", http=409)
    if data.get("sort_order") is not None:
        sort = _clean_sort(data["sort_order"])
    else:
        last = ExpenseType.objects.for_tenant(tenant).aggregate(m=Max("sort_order"))["m"] or 0
        sort = min(last + 10, 9999)
    try:
        with transaction.atomic():
            return ExpenseType.objects.create(tenant=tenant, name=name, name_ml=name_ml, sort_order=sort)
    except IntegrityError:
        raise ExpenseError("A type with this name already exists", code="type_exists", field="name", http=409)


@transaction.atomic
def update_type(tenant: Tenant, viewer: Viewer, type_id, *, data: dict) -> tuple[ExpenseType, dict, dict]:
    t = ExpenseType.objects.for_tenant(tenant).select_for_update().filter(pk=type_id).first()
    if t is None or (t.is_salary and not viewer.salary):
        raise ExpenseError("Expense type not found", code="not_found", http=404)
    before = type_payload(t)
    if "name" in data:
        name = _text(data.get("name"), field="name", max_len=NAME_MAX)
        if not name:
            raise _invalid("name", "name is required")
        if _name_taken(tenant, name, exclude_pk=t.pk):
            raise ExpenseError("A type with this name already exists", code="type_exists", field="name", http=409)
        t.name = name
    if "name_ml" in data:
        t.name_ml = _text(data.get("name_ml"), field="name_ml", max_len=NAME_MAX)
    if "is_active" in data:
        if not isinstance(data["is_active"], bool):
            raise _invalid("is_active", "is_active must be true or false")
        t.is_active = data["is_active"]
    if "sort_order" in data:
        t.sort_order = _clean_sort(data["sort_order"])
    t.save()
    return t, before, type_payload(t)


# --- payloads ------------------------------------------------------------------------------

def _person(user: User | None) -> dict | None:
    if user is None:
        return None
    return {"id": str(user.id), "name": display_name(user)}


def display_name(user: User | None) -> str:
    """Full name (staff.md § Staff with no login), else the sign-in name with a capital."""
    full = (getattr(user, "full_name", "") or "").strip()
    if full:
        return full
    name = (getattr(user, "login_name", "") or "").strip()
    return name[:1].upper() + name[1:] if name else ""


def expense_payload(tenant: Tenant, e: Expense, viewer: Viewer) -> dict:
    session = e.cash_session
    return {
        "id": str(e.id),
        "number": e.number,
        "branch": {"id": str(e.branch.id), "code": e.branch.code, "name": e.branch.name},
        "type": {
            "id": str(e.expense_type_id),
            "name": e.type_name,
            "name_ml": e.type_name_ml,
            "is_salary": e.is_salary,
        },
        "amount": str(money(e.amount)),
        "currency_code": e.currency_code,
        "method": e.method,
        "paid_to": e.paid_to,
        "note": e.note,
        "staff": (
            {"id": str(e.staff_id), "name": e.staff_name or display_name(e.staff)} if e.staff_id else None
        ),
        "salary_month": month_text(e.salary_month) or None,
        "status": e.status,
        "created_at": e.created_at.isoformat(),
        "created_at_local": local_text(tenant, e.created_at),
        "date": local_date(tenant, e.created_at).isoformat(),
        "created_by": _person(e.created_by),
        "cancelled_at": e.cancelled_at.isoformat() if e.cancelled_at else None,
        "cancelled_at_local": local_text(tenant, e.cancelled_at),
        "cancelled_by": _person(e.cancelled_by),
        "cancel_reason": e.cancel_reason,
        "till": (
            {
                "session_id": str(session.id),
                "status": session.status,
                "business_date": session.business_date.isoformat(),
            }
            if session is not None
            else None
        ),
        "can_cancel": cancel_refusal(e, viewer) is None,
        "client_uuid": str(e.client_uuid) if e.client_uuid else None,
    }


def _shop_address(tenant: Tenant, branch: Branch) -> str:
    if (branch.address or "").strip():
        return branch.address.strip()
    for field in ("city", "address_line1"):
        value = (getattr(tenant, field, "") or "").strip()
        if value:
            return value
    return ""


def voucher_payload(tenant: Tenant, e: Expense, *, is_copy: bool = False) -> dict:
    """The slip (expenses.md § Voucher slip): browser print and the print job payload."""
    when = local_text(tenant, e.created_at)
    method = e.method.upper()
    type_up = (e.type_name or "").upper()
    salary_month = e.salary_month.strftime("%b %Y") if e.salary_month else ""
    rows = [{"label": "Voucher", "value": e.number}, {"label": "Date", "value": when},
            {"label": "Type", "value": type_up}]
    if e.is_salary and e.staff_id:
        rows.append({"label": "Staff", "value": e.staff_name})
        if salary_month:
            rows.append({"label": "For", "value": salary_month})
    if e.paid_to:
        rows.append({"label": "Paid to", "value": e.paid_to})
    if e.note:
        rows.append({"label": "Note", "value": e.note})
    rows.append({"label": "Paid by", "value": method})
    given_by = display_name(e.created_by) or "Staff"
    return {
        "doc": "expense_voucher",
        "title": "SALARY VOUCHER" if e.is_salary else "EXPENSE VOUCHER",
        "shop_name": tenant.name,
        "address": _shop_address(tenant, e.branch),
        "branch_name": e.branch.name,
        "number": e.number,
        "date_local": when,
        "type": type_up,
        "type_ml": e.type_name_ml,
        "staff_name": e.staff_name if e.is_salary else "",
        "salary_month": salary_month,
        "paid_to": e.paid_to,
        "note": e.note,
        "method": method,
        "amount": str(money(e.amount)),
        "currency_code": e.currency_code,
        "given_by": given_by,
        "cancelled": e.status == Expense.Status.CANCELLED,
        "cancel_reason": e.cancel_reason,
        "is_copy": bool(is_copy),
        "rows": rows,
        "footer": [f"Given by: {given_by}", "Received: ________________"],
    }


def voucher_print(tenant: Tenant, e: Expense, *, switch_needed: bool, is_copy: bool = False) -> dict:
    """Queue the slip on the bill printer when it can print it (expenses.md § Voucher slip)."""
    from apps.printjobs import services as print_services

    out = {
        "status": print_services.VOUCHER_OFF,
        "reason": None,
        "job_id": None,
        "min_print_app": ".".join(map(str, print_services.EXPENSE_VOUCHER_AGENT_VERSION)),
    }
    if switch_needed and not get_settings(tenant).voucher_print:
        return out
    job, status, reason = print_services.enqueue_expense_voucher(
        tenant=tenant,
        branch_id=e.branch_id,
        payload=voucher_payload(tenant, e, is_copy=is_copy),
        # One automatic slip per entry; copies are new jobs.
        client_uuid=None if is_copy else uuid.uuid5(uuid.NAMESPACE_URL, f"expense-voucher:{e.id}"),
    )
    out.update(status=status, reason=reason, job_id=str(job.id) if job else None)
    return out


# --- book / cancel ------------------------------------------------------------------------

def _clean_client_uuid(raw) -> uuid.UUID | None:
    if raw in (None, ""):
        return None
    try:
        return uuid.UUID(str(raw))
    except (TypeError, ValueError, AttributeError):
        raise _invalid("client_uuid", "client_uuid must be a UUID")


def _salary_staff(tenant: Tenant, raw) -> User:
    if raw in (None, ""):
        raise _invalid("staff_id", "Pick the staff member this salary is for")
    try:
        staff_id = uuid.UUID(str(raw))
    except (TypeError, ValueError, AttributeError):
        raise _invalid("staff_id", "Staff member not found")
    staff = User.objects.filter(tenant=tenant, pk=staff_id).first()
    if staff is None:
        raise _invalid("staff_id", "Staff member not found")
    if staff.role == User.Role.OWNER:
        raise _invalid("staff_id", "The owner is not on the salary sheet")
    return staff


def find_by_client_uuid(tenant: Tenant, client_uuid) -> Expense | None:
    if client_uuid is None:
        return None
    return Expense.objects.for_tenant(tenant).filter(client_uuid=client_uuid).first()


def create_expense(
    *, tenant: Tenant, branch: Branch | None, viewer: Viewer, data: dict
) -> tuple[Expense, bool]:
    """Book one entry. ``(expense, created)``: a repeat ``client_uuid`` returns the first one."""
    client_uuid = _clean_client_uuid(data.get("client_uuid"))
    existing = find_by_client_uuid(tenant, client_uuid)
    if existing is not None:
        return existing, False
    if branch is None or branch.tenant_id != tenant.id:
        raise _invalid("branch", "No branch for this shop")

    ensure_default_types(tenant)
    type_id = data.get("expense_type_id")
    etype = None
    try:
        etype = (
            ExpenseType.objects.for_tenant(tenant).filter(pk=uuid.UUID(str(type_id)), is_active=True).first()
            if type_id
            else None
        )
    except (TypeError, ValueError, AttributeError):
        etype = None
    if etype is None:
        raise _invalid("expense_type_id", "Pick an expense type")
    if etype.is_salary and not viewer.salary:
        raise ExpenseError("Only the owner can pay salary", code="salary_forbidden", http=403)

    amount = clean_amount(data.get("amount"))
    method = str(data.get("method") or "").strip().lower()
    if method not in Expense.Method.values:
        raise _invalid("method", "method must be cash or upi")
    paid_to = _text(data.get("paid_to"), field="paid_to", max_len=PAID_TO_MAX)
    note = _text(data.get("note"), field="note", max_len=NOTE_MAX)

    staff = None
    salary_month = None
    if etype.is_salary:
        staff = _salary_staff(tenant, data.get("staff_id"))
        this_month = shop_today(tenant).replace(day=1)
        raw_month = data.get("salary_month")
        salary_month = parse_month(raw_month, field="salary_month") if raw_month else this_month
        if not (
            _add_months(this_month, -SALARY_MONTHS_BACK) <= salary_month <= _add_months(this_month, SALARY_MONTHS_AHEAD)
        ):
            raise _invalid(
                "salary_month",
                f"salary_month can be up to {SALARY_MONTHS_BACK} months back or {SALARY_MONTHS_AHEAD} ahead",
            )
    else:
        if data.get("staff_id"):
            raise _invalid("staff_id", "Only a salary entry has a staff member")
        if data.get("salary_month"):
            raise _invalid("salary_month", "Only a salary entry has a salary month")

    try:
        with transaction.atomic():
            session = None
            if method == Expense.Method.CASH and tenant.has_feature(DAY_CLOSE_MODULE):
                from apps.cashdesk.services import lock_open_session

                session = lock_open_session(tenant, branch)
            expense = Expense.objects.create(
                tenant=tenant,
                number=next_running_number(tenant, NUMBER_KEY, Expense),
                branch=branch,
                expense_type=etype,
                type_name=etype.name,
                type_name_ml=etype.name_ml,
                is_salary=etype.is_salary,
                amount=amount,
                currency_code=(tenant.currency_code or "INR")[:3],
                method=method,
                paid_to=paid_to,
                note=note,
                staff=staff,
                staff_name=display_name(staff)[:64] if staff else "",
                salary_month=salary_month,
                cash_session=session,
                created_by=viewer.user,
                client_uuid=client_uuid,
            )
    except IntegrityError:
        # A concurrent save with the same client_uuid won.
        again = find_by_client_uuid(tenant, client_uuid)
        if again is not None:
            return again, False
        raise
    return expense, True


def create_audit_payload(expense: Expense) -> dict:
    """The ``expense.create`` audit payload (Expenses › add and Payroll › Pay write the same)."""
    return {
        "number": expense.number,
        "type": expense.type_name,
        "amount": str(expense.amount),
        "method": expense.method,
        "paid_to": expense.paid_to,
        "is_salary": expense.is_salary,
        "staff_id": str(expense.staff_id) if expense.staff_id else "",
        "salary_month": month_text(expense.salary_month),
        "branch": expense.branch.code,
        "in_till": bool(expense.cash_session_id),
    }


def cancel_expense(*, tenant: Tenant, branch: Branch | None, viewer: Viewer, expense_id, reason) -> Expense:
    reason = "" if reason is None else str(reason).strip()
    if not REASON_MIN <= len(reason) <= REASON_MAX:
        raise _invalid("reason", f"Give a reason ({REASON_MIN} to {REASON_MAX} characters)")
    with transaction.atomic():
        found = get_visible(tenant, viewer, branch, expense_id)
        # Lock the till first (as a close does), then the entry.
        if found.cash_session_id:
            from apps.cashdesk.models import CashSession

            CashSession.objects.select_for_update().filter(pk=found.cash_session_id).first()
        expense = (
            Expense.objects.for_tenant(tenant)
            .select_for_update(of=("self",))
            .select_related("branch", "created_by", "cancelled_by", "staff", "cash_session")
            .get(pk=found.pk)
        )
        refusal = cancel_refusal(expense, viewer)
        if refusal == "already_cancelled":
            raise ExpenseError("This entry is already cancelled", code="already_cancelled", http=409)
        if refusal:
            raise ExpenseError(
                "You can cancel only your own entries while the day is open. Ask the owner or manager.",
                code="cancel_forbidden",
                http=403,
            )
        expense.status = Expense.Status.CANCELLED
        expense.cancelled_by = viewer.user
        expense.cancelled_at = timezone.now()
        expense.cancel_reason = reason
        expense.save(update_fields=["status", "cancelled_by", "cancelled_at", "cancel_reason", "updated_at"])
        return expense


# --- lists, totals, suggestions --------------------------------------------------------------

def totals(qs: QuerySet, *, includes_salary: bool) -> dict:
    by = {m: Decimal("0") for m in Expense.Method.values}
    count = 0
    for row in qs.filter(status=Expense.Status.ACTIVE).values("method").annotate(
        t=Coalesce(Sum("amount"), Decimal("0")), n=Count("id")
    ):
        by[row["method"]] = row["t"]
        count += row["n"]
    cancelled = qs.filter(status=Expense.Status.CANCELLED).aggregate(
        t=Coalesce(Sum("amount"), Decimal("0")), n=Count("id")
    )
    return {
        "count": count,
        "total": str(money(sum(by.values(), Decimal("0")))),
        "by_method": {m: str(money(v)) for m, v in by.items()},
        "cancelled_count": cancelled["n"],
        "cancelled_total": str(money(cancelled["t"])),
        "includes_salary": includes_salary,
    }


def list_filter(tenant: Tenant, viewer: Viewer, branch: Branch | None, params) -> tuple[QuerySet, dict]:
    """The list endpoint's queryset (newest first) and ``meta`` without pagination."""
    start_day, end_day = resolve_range(tenant, params.get("from"), params.get("to"))
    clamped = False
    if not viewer.manage:
        lo, hi = cashier_window(tenant)
        if start_day < lo or end_day > hi:
            clamped = True
            start_day, end_day = max(start_day, lo), min(end_day, hi)
            if start_day > end_day:
                start_day = end_day = hi
    qs = visible(tenant, viewer, branch)
    start, end = day_bounds(tenant, start_day, end_day)
    qs = qs.filter(created_at__gte=start, created_at__lte=end)
    if viewer.manage:
        from apps.reporting.services import resolve_report_branch

        try:
            pick = resolve_report_branch(tenant=tenant, branch_param=params.get("branch"))
        except ValueError as exc:
            raise _invalid("branch", str(exc))
        if pick is not None:
            qs = qs.filter(branch=pick)
    for key, field in (("type", "expense_type_id"), ("staff", "staff_id")):
        raw = params.get(key)
        if raw:
            try:
                qs = qs.filter(**{field: uuid.UUID(str(raw))})
            except ValueError:
                raise _invalid(key, f"{key} must be an id")
    method = (params.get("method") or "").strip().lower()
    if method:
        if method not in Expense.Method.values:
            raise _invalid("method", "method must be cash or upi")
        qs = qs.filter(method=method)
    if str(params.get("mine") or "") in ("1", "true"):
        qs = qs.filter(created_by=viewer.user)
    q = (params.get("q") or "").strip()
    if q:
        qs = qs.filter(Q(number__icontains=q) | Q(paid_to__icontains=q) | Q(note__icontains=q))
    meta = {
        "date_from": start_day.isoformat(),
        "date_to": end_day.isoformat(),
        "clamped": clamped,
        "currency_code": tenant.currency_code or "INR",
        "totals": totals(qs, includes_salary=viewer.salary),
    }
    status = (params.get("status") or "all").strip().lower()
    if status not in ("all", "active", "cancelled"):
        raise _invalid("status", "status must be active, cancelled or all")
    if status != "all":
        qs = qs.filter(status=status)
    qs = qs.select_related("branch", "created_by", "cancelled_by", "staff", "cash_session").order_by(
        "-created_at", "-number"
    )
    return qs, meta


def paid_to_suggestions(tenant: Tenant, viewer: Viewer, branch: Branch | None, params) -> list[dict]:
    qs = Expense.objects.for_tenant(tenant).exclude(paid_to="")
    if not viewer.salary:
        qs = qs.filter(is_salary=False)
    q = (params.get("q") or "").strip()
    if q:
        qs = qs.filter(paid_to__icontains=q)
    raw_type = params.get("type")
    if raw_type:
        try:
            qs = qs.filter(expense_type_id=uuid.UUID(str(raw_type)))
        except ValueError:
            raise _invalid("type", "type must be an id")
    rows: dict[str, dict] = {}
    for name, at in qs.order_by("-created_at").values_list("paid_to", "created_at")[:2000]:
        key = name.strip().lower()
        row = rows.get(key)
        if row is None:
            rows[key] = {"name": name.strip(), "count": 1, "last_used_at": at.isoformat()}
        else:
            row["count"] += 1
    ordered = sorted(rows.values(), key=lambda r: (-r["count"], r["name"].lower()))
    return ordered[:SUGGESTIONS_MAX]


# --- report -------------------------------------------------------------------------------------

def build_report(tenant: Tenant, viewer: Viewer, params) -> dict:
    from apps.reporting.services import net_sales_for_range, resolve_report_branch

    start_day, end_day = resolve_range(tenant, params.get("from"), params.get("to"))
    try:
        branch = resolve_report_branch(tenant=tenant, branch_param=params.get("branch"))
    except ValueError as exc:
        raise _invalid("branch", str(exc))
    start, end = day_bounds(tenant, start_day, end_day)
    qs = Expense.objects.for_tenant(tenant).filter(created_at__gte=start, created_at__lte=end)
    if branch is not None:
        qs = qs.filter(branch=branch)
    if not viewer.salary:
        qs = qs.filter(is_salary=False)
    t = totals(qs, includes_salary=viewer.salary)
    live = qs.filter(status=Expense.Status.ACTIVE)

    by_type = [
        {
            "type_id": str(r["expense_type_id"]),
            "name": r["expense_type__name"],
            "name_ml": r["expense_type__name_ml"],
            "is_salary": r["is_salary"],
            "count": r["n"],
            "total": money(r["t"]),
        }
        for r in live.values("expense_type_id", "expense_type__name", "expense_type__name_ml", "is_salary")
        .annotate(t=Sum("amount"), n=Count("id"))
        .order_by()
    ]
    by_type.sort(key=lambda r: (-r["total"], r["name"].lower()))

    paid: dict[str, dict] = {}
    for name, amount in live.order_by("-created_at").values_list("paid_to", "amount"):
        key = name.strip().lower()
        row = paid.setdefault(key, {"paid_to": name.strip(), "count": 0, "total": Decimal("0")})
        row["count"] += 1
        row["total"] += amount
    by_paid_to = sorted(paid.values(), key=lambda r: (r["paid_to"] == "", -r["total"], r["paid_to"].lower()))

    days: dict[date, dict] = {}
    d = start_day
    while d <= end_day:
        days[d] = {"date": d.isoformat(), "count": 0, "total": Decimal("0")}
        d += timedelta(days=1)
    for at, amount in live.values_list("created_at", "amount"):
        row = days.get(local_date(tenant, at))
        if row is not None:
            row["count"] += 1
            row["total"] += amount

    sales = net_sales_for_range(tenant, start, end, branch)
    expenses_total = Decimal(t["total"])
    return {
        "date_from": start_day.isoformat(),
        "date_to": end_day.isoformat(),
        "timezone": tenant.timezone or "Asia/Kolkata",
        "currency_code": tenant.currency_code or "INR",
        "branch": {"id": str(branch.id), "code": branch.code, "name": branch.name} if branch else None,
        "branch_scope": "branch" if branch else "all",
        "includes_salary": viewer.salary,
        "count": t["count"],
        "total": t["total"],
        "by_method": t["by_method"],
        "cancelled_count": t["cancelled_count"],
        "cancelled_total": t["cancelled_total"],
        "by_type": [{**r, "total": str(money(r["total"]))} for r in by_type],
        "by_paid_to": [{**r, "total": str(money(r["total"]))} for r in by_paid_to],
        "by_day": [{**r, "total": str(money(r["total"]))} for r in days.values()],
        "sales": {
            "net_sales_total": str(money(sales["net_sales_total"])),
            "sales_total": str(money(sales["sales_total"])),
            "credit_notes_total": str(money(sales["credit_notes_total"])),
            "closed_invoices": sales["closed_invoices"],
        },
        "left": str(money(sales["net_sales_total"] - expenses_total)),
        "_qs": qs,
    }


CSV_HEADER = [
    "Date", "Time", "Voucher", "Type", "Type (second name)", "Amount", "Currency", "Paid by",
    "Paid to", "Staff", "Salary month", "Note", "Branch", "Entered by", "Status", "Cancelled by",
    "Cancel reason",
]


def report_csv(tenant: Tenant, qs: QuerySet) -> bytes:
    from apps.core.shift_report import csv_cell

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(CSV_HEADER)
    tz = shop_tz(tenant)
    for e in qs.select_related("branch", "created_by", "cancelled_by").order_by("created_at", "number"):
        local = e.created_at.astimezone(tz)
        writer.writerow(
            [
                csv_cell(v)
                for v in (
                    local.date().isoformat(),
                    local.strftime("%H:%M"),
                    e.number,
                    e.type_name,
                    e.type_name_ml,
                    str(money(e.amount)),
                    e.currency_code,
                    e.get_method_display(),
                    e.paid_to,
                    e.staff_name,
                    month_text(e.salary_month),
                    e.note,
                    e.branch.name,
                    display_name(e.created_by),
                    e.get_status_display(),
                    display_name(e.cancelled_by),
                    e.cancel_reason,
                )
            ]
        )
    return ("﻿" + buf.getvalue()).encode("utf-8")


# --- salary sheet ---------------------------------------------------------------------------------

def _sheet_row(user: User, amount: Decimal | None, paid: Decimal, payments: int, last_at) -> dict:
    return {
        "staff": {
            "id": str(user.id),
            "name": display_name(user),
            "role": user.role,
            "is_active": user.is_active,
        },
        "monthly_amount": str(money(amount)) if amount is not None else None,
        "paid": str(money(paid)),
        "payments": payments,
        "balance": str(money(amount - paid)) if amount is not None else None,
        "last_paid_at": last_at.isoformat() if last_at else None,
    }


def salary_sheet(tenant: Tenant, month: date) -> dict:
    paid_rows = {
        r["staff_id"]: r
        for r in Expense.objects.for_tenant(tenant)
        .filter(is_salary=True, status=Expense.Status.ACTIVE, salary_month=month, staff__isnull=False)
        .values("staff_id")
        .annotate(t=Sum("amount"), n=Count("id"), last=Max("created_at"))
        .order_by()
    }
    amounts = {
        s.user_id: s.monthly_amount for s in StaffSalary.objects.for_tenant(tenant)
    }
    users = (
        User.objects.filter(tenant=tenant)
        .exclude(role=User.Role.OWNER)
        .filter(Q(is_active=True) | Q(pk__in=list(paid_rows)))
        .order_by("login_name")
    )
    rows = []
    tot_monthly = tot_paid = tot_balance = Decimal("0")
    for user in users:
        paid = paid_rows.get(user.pk)
        amount = amounts.get(user.pk)
        paid_sum = paid["t"] if paid else Decimal("0")
        rows.append(
            _sheet_row(user, amount, paid_sum, paid["n"] if paid else 0, paid["last"] if paid else None)
        )
        tot_paid += paid_sum
        if amount is not None:
            tot_monthly += amount
            tot_balance += amount - paid_sum
    rows.sort(key=lambda r: r["staff"]["name"].lower())
    return {
        "month": month_text(month),
        "currency_code": tenant.currency_code or "INR",
        "rows": rows,
        "totals": {
            "monthly": str(money(tot_monthly)),
            "paid": str(money(tot_paid)),
            "balance": str(money(tot_balance)),
        },
    }


def sheet_row_for(tenant: Tenant, user: User, month: date) -> dict:
    for row in salary_sheet(tenant, month)["rows"]:
        if row["staff"]["id"] == str(user.id):
            return row
    setting = StaffSalary.objects.for_tenant(tenant).filter(user=user).first()
    return _sheet_row(user, setting.monthly_amount if setting else None, Decimal("0"), 0, None)


@transaction.atomic
def set_salary(tenant: Tenant, actor: User, user_id, raw_amount) -> tuple[User, str | None, str | None]:
    try:
        user = User.objects.filter(tenant=tenant, pk=uuid.UUID(str(user_id))).first()
    except (TypeError, ValueError, AttributeError):
        user = None
    if user is None:
        raise ExpenseError("Staff member not found", code="not_found", http=404)
    if user.role == User.Role.OWNER:
        raise _invalid("staff_id", "The owner is not on the salary sheet")
    row = StaffSalary.objects.for_tenant(tenant).select_for_update().filter(user=user).first()
    before = str(money(row.monthly_amount)) if row else None
    if raw_amount is None:
        if row is not None:
            row.delete()
        return user, before, None
    amount = clean_amount(raw_amount, field="monthly_amount", allow_zero=True)
    if row is None:
        StaffSalary.objects.create(
            tenant=tenant, user=user, monthly_amount=amount,
            currency_code=(tenant.currency_code or "INR")[:3], updated_by=actor,
        )
    elif row.monthly_amount != amount:
        row.monthly_amount = amount
        row.updated_by = actor
        row.save(update_fields=["monthly_amount", "updated_by", "updated_at"])
    return user, before, str(amount)
