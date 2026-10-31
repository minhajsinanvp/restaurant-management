"""Attendance report / day view: who worked which days, hours, breaks, late / early —
docs/v2/types/staff-shifts.md § Attendance report and § Attendance day view (report v2).

Pure computation over ``StaffShift`` rows of both sources (POS clock in/out and fingerprint);
HTTP lives in ``shift_views.AttendanceReportView``. The work-hours rules live in the biometric app
and are read lazily (``load_rules``), never imported at module level and never created here.
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Min, Q
from django.utils import timezone

from apps.core.models import Branch, StaffShift, Tenant, User
from apps.core.shift_services import AUTO_CLOSE_NOTE, _tenant_tz

MAX_REPORT_DAYS = 31
EXPORTS = ("daily", "summary")
SOURCE_ORDER = (
    StaffShift.Source.MANUAL,
    StaffShift.Source.BIOMETRIC,
    StaffShift.Source.ADMIN,
    StaffShift.Source.REQUEST,
)
_CSV_INJECTION_LEAD = ("=", "+", "-", "@", "\t", "\r")

# Day status values; a day with shifts is still_in > half_day > present, a day without one is
# not_joined (before the account existed) > absent / not_in / upcoming (vs the shop's today).
PRESENT_STATUSES = ("present", "half_day", "still_in")
STATUS_LABELS = {
    "present": "Present",
    "half_day": "Half day",
    "still_in": "Still in",
    "absent": "Absent",
    "not_in": "Not in yet",
    "upcoming": "Upcoming",
    "not_joined": "Not joined",
}
CSV_SKIP_STATUSES = ("upcoming", "not_joined")
SOURCE_LABELS = {
    StaffShift.Source.MANUAL: "POS",
    StaffShift.Source.BIOMETRIC: "Fingerprint",
    StaffShift.Source.ADMIN: "Admin",
    StaffShift.Source.REQUEST: "Request",
}

DAILY_HEADER = [
    "Date", "Staff", "Role", "Device ID", "Status", "Shift", "First in", "Last out", "Working hours",
    "Break hours", "Total hours", "Late by (min)", "Early by (min)", "Punches", "Notes",
]
SUMMARY_HEADER = [
    "Staff", "Role", "Device ID", "Shift", "Days present", "Half days", "Absent", "Late days",
    "Early days", "Working hours", "Break hours", "Open shifts", "Missed clock-outs",
]


class ReportError(ValueError):
    """Bad report request → 400 ``validation_error``."""


def _parse_date(raw: str) -> date:
    try:
        return date.fromisoformat(raw.strip())
    except ValueError:
        raise ReportError("Dates must be YYYY-MM-DD") from None


def parse_range(from_raw: str | None, to_raw: str | None, day_raw: str | None = None) -> tuple[date, date]:
    """``from`` / ``to`` shop dates (both required, ``to ≥ from``, at most 31 dates), or
    ``date`` = the day view shortcut for ``from = to = date`` (wins over from / to)."""
    if day_raw:
        day = _parse_date(day_raw)
        return day, day
    if not from_raw or not to_raw:
        raise ReportError("from and to dates (or date) are required (YYYY-MM-DD)")
    date_from = _parse_date(from_raw)
    date_to = _parse_date(to_raw)
    if date_to < date_from:
        raise ReportError("to must be on or after from")
    if (date_to - date_from).days + 1 > MAX_REPORT_DAYS:
        raise ReportError(f"Date range max {MAX_REPORT_DAYS} days")
    return date_from, date_to


def is_auto_closed(shift: StaffShift) -> bool:
    """Closed by the biometric rule at its own start time (no clock-out punch)."""
    return shift.clocked_out_at is not None and AUTO_CLOSE_NOTE in (shift.note or "")


def _has_real_out(shift: StaffShift) -> bool:
    return shift.clocked_out_at is not None and not is_auto_closed(shift)


def _hhmm(value: datetime, tz) -> str:
    return value.astimezone(tz).strftime("%H:%M")


def _time_text(value: time | None) -> str | None:
    return value.strftime("%H:%M") if value is not None else None


# ---------------------------------------------------------------------------
# Work-hours rules (biometric.md § Work hours)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class WorkRules:
    work_start: time | None = None
    work_end: time | None = None
    late_grace_minutes: int = 0
    half_day_minutes: int | None = None
    staff_hours: dict = field(default_factory=dict)  # user_id → (work_start, work_end)

    def hours_for(self, user_id) -> tuple[time | None, time | None]:
        """The person's own times, else the shop default; a half-set pair counts as none."""
        start, end = self.staff_hours.get(user_id, (self.work_start, self.work_end))
        if start is None or end is None or start == end:
            return None, None
        return start, end

    def as_dict(self) -> dict:
        start, end = (self.work_start, self.work_end) if self.work_start and self.work_end else (None, None)
        return {
            "work_start": _time_text(start),
            "work_end": _time_text(end),
            "late_grace_minutes": self.late_grace_minutes,
            "half_day_minutes": self.half_day_minutes,
        }


BIOMETRIC_FEATURE = "hr.biometric"  # the module that owns the rules (biometric.md § Work hours)


def load_rules(tenant: Tenant) -> WorkRules:
    """Read the shop's work-hours rules from the biometric app without importing it at module
    level and without creating rows. No settings row, or the module switched off = no rules
    (the owner can't see or edit them then)."""
    from django.apps import apps as django_apps

    if not tenant.has_feature(BIOMETRIC_FEATURE):
        return WorkRules()
    try:
        settings_model = django_apps.get_model("biometric", "AttendanceSettings")
        hours_model = django_apps.get_model("biometric", "StaffWorkHours")
    except LookupError:  # biometric app not installed
        return WorkRules()
    staff_hours = {
        row.user_id: (row.work_start, row.work_end) for row in hours_model.objects.filter(tenant=tenant)
    }
    row = settings_model.objects.filter(tenant=tenant).first()
    if row is None:
        return WorkRules(staff_hours=staff_hours)
    return WorkRules(
        work_start=row.work_start,
        work_end=row.work_end,
        late_grace_minutes=int(row.late_grace_minutes or 0),
        half_day_minutes=row.half_day_minutes,
        staff_hours=staff_hours,
    )


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


def _empty_day(day: date, status: str) -> dict:
    return {
        "date": day.isoformat(),
        "status": status,
        "first_in": None,
        "last_out": None,
        "worked_seconds": 0,
        "break_seconds": 0,
        "total_seconds": None,
        "shifts": 0,
        "open": False,
        "missed_out": False,
        "sources": [],
        "punches": [],
        "entries": [],
        "late_minutes": None,
        "early_minutes": None,
    }


def _whole_minutes(delta: timedelta) -> int:
    return int(delta.total_seconds() // 60)


def build_day(
    day: date,
    shifts: list[StaffShift],
    *,
    tz,
    hours: tuple[time | None, time | None],
    rules: WorkRules,
    today: date,
    joined: date,
) -> dict:
    """One ``AttendanceDay``. ``shifts`` = the person's shifts whose clock-in is on ``day``
    (shop-local), in clock-in order."""
    if not shifts:
        if day < joined:
            return _empty_day(day, "not_joined")
        if day < today:
            return _empty_day(day, "absent")
        return _empty_day(day, "not_in" if day == today else "upcoming")

    first_in = shifts[0].clocked_in_at
    open_count = sum(1 for s in shifts if s.clocked_out_at is None)
    missed = sum(1 for s in shifts if is_auto_closed(s))
    real = [s for s in shifts if _has_real_out(s)]
    worked = sum(max(0, int((s.clocked_out_at - s.clocked_in_at).total_seconds())) for s in real)
    # Break: next clock-in − previous real clock-out, for consecutive shifts of the day.
    breaks = 0
    for prev, nxt in zip(shifts, shifts[1:]):
        if _has_real_out(prev):
            gap = int((nxt.clocked_in_at - prev.clocked_out_at).total_seconds())
            if gap >= 0:
                breaks += gap
    last_real_out = max((s.clocked_out_at for s in real), default=None)
    closed_day = not open_count and last_real_out is not None

    punches: list[tuple[datetime, dict]] = []
    for s in shifts:  # stable sort below keeps out-before-next-in at the same minute
        punches.append((s.clocked_in_at, {"time": _hhmm(s.clocked_in_at, tz), "kind": "in",
                                          "source": s.source, "next_day": False}))
        if _has_real_out(s):
            out_local = s.clocked_out_at.astimezone(tz)
            punches.append((s.clocked_out_at, {"time": out_local.strftime("%H:%M"), "kind": "out",
                                               "source": s.source, "next_day": out_local.date() > day}))
    punches.sort(key=lambda item: item[0])

    # One row per shift for Admin Edit / Remove and the app's "remove" pick (staff-shifts.md
    # § Report additions); out is null while open or when auto-closed.
    entries = []
    for s in shifts:
        real_out = s.clocked_out_at.astimezone(tz) if _has_real_out(s) else None
        entries.append({
            "id": str(s.id),
            "in": _hhmm(s.clocked_in_at, tz),
            "out": real_out.strftime("%H:%M") if real_out else None,
            "out_next_day": bool(real_out and real_out.date() > day),
            "source": s.source,
            "open": s.clocked_out_at is None,
            "missed_out": is_auto_closed(s),
            "edited": getattr(s, "edited_at", None) is not None,
        })

    late = early = None
    start_t, end_t = hours
    if start_t is not None and end_t is not None:
        grace = rules.late_grace_minutes
        expected_start = datetime.combine(day, start_t, tzinfo=tz)
        end_day = day if end_t > start_t else day + timedelta(days=1)  # night shift ends next day
        expected_end = datetime.combine(end_day, end_t, tzinfo=tz)
        late_by = _whole_minutes(first_in - expected_start)
        late = late_by if late_by > grace else 0
        if closed_day:
            early_by = _whole_minutes(expected_end - last_real_out)
            early = early_by if early_by > grace else 0

    if open_count:
        status = "still_in"
    elif rules.half_day_minutes is not None and not missed and worked < rules.half_day_minutes * 60:
        status = "half_day"
    else:
        status = "present"

    sources = {s.source for s in shifts}
    return {
        "date": day.isoformat(),
        "status": status,
        "first_in": _hhmm(first_in, tz),
        # null while a shift is still open, or when no shift that day had a real clock-out
        "last_out": _hhmm(last_real_out, tz) if closed_day else None,
        "worked_seconds": worked,
        "break_seconds": breaks,
        "total_seconds": int((last_real_out - first_in).total_seconds()) if closed_day else None,
        "shifts": len(shifts),
        "open": bool(open_count),
        "missed_out": bool(missed),
        "sources": [s for s in SOURCE_ORDER if s in sources],
        "punches": [p for _, p in punches],
        "entries": entries,
        "late_minutes": late,
        "early_minutes": early,
        # counters used by the row totals (removed before returning)
        "_open": open_count,
        "_missed": missed,
    }


def build_report(
    *,
    tenant: Tenant,
    date_from: date,
    date_to: date,
    user: User | None = None,
    branch: Branch | None = None,
    rules: WorkRules | None = None,
    today: date | None = None,
) -> dict:
    """``AttendanceReport`` for the shop. ``user`` / ``branch`` must already belong to ``tenant``."""
    if user is not None and user.tenant_id != tenant.id:
        raise ReportError("Staff member not found")
    if branch is not None and branch.tenant_id != tenant.id:
        raise ReportError("Branch not found")
    tz = _tenant_tz(tenant)
    rules = rules if rules is not None else load_rules(tenant)
    today = today or timezone.now().astimezone(tz).date()
    start = datetime.combine(date_from, time.min, tzinfo=tz)
    end = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=tz)

    qs = StaffShift.objects.for_tenant(tenant).filter(clocked_in_at__gte=start, clocked_in_at__lt=end)
    if branch is not None:
        qs = qs.filter(branch=branch)
    if user is not None:
        qs = qs.filter(user=user)
    shifts = list(
        qs.order_by("clocked_in_at", "created_at").only(
            "id", "user_id", "clocked_in_at", "clocked_out_at", "source", "note", "edited_at"
        )
    )
    by_day: dict[tuple, list[StaffShift]] = {}
    for shift in shifts:
        key = (shift.user_id, shift.clocked_in_at.astimezone(tz).date())
        by_day.setdefault(key, []).append(shift)

    # Every active staff member (absent people show up) + inactive ones who worked; an owner
    # only with a shift in the range or a device ID. ``user`` = just that person.
    worked_ids = {s.user_id for s in shifts}
    if user is not None:
        staff = [user]
    else:
        staff = [
            person
            for person in User.objects.filter(tenant=tenant)
            .filter(Q(is_active=True) | Q(pk__in=worked_ids))
            .order_by("login_name")
            if person.role != User.Role.OWNER or person.id in worked_ids or person.biometric_ref
        ]

    # "Joined" = the account's creation date, or the first shift if earlier (punches replayed when
    # a device ID is linked can predate the account) — those dates are never "absent".
    first_shift = dict(
        StaffShift.objects.for_tenant(tenant)
        .filter(user__in=[p.id for p in staff])
        .order_by()
        .values("user_id")
        .annotate(first=Min("clocked_in_at"))
        .values_list("user_id", "first")
    )

    span = (date_to - date_from).days + 1
    dates = [date_from + timedelta(days=i) for i in range(span)]
    rows = []
    for person in staff:
        hours = rules.hours_for(person.id)
        joined = min(person.date_joined, first_shift.get(person.id) or person.date_joined).astimezone(tz).date()
        days: dict[str, dict] = {}
        counts = {"open": 0, "missed": 0}
        for day in dates:
            entry = build_day(
                day, by_day.get((person.id, day), []), tz=tz, hours=hours, rules=rules, today=today, joined=joined
            )
            counts["open"] += entry.pop("_open", 0)
            counts["missed"] += entry.pop("_missed", 0)
            days[entry["date"]] = entry
        values = list(days.values())
        rows.append(
            {
                "user_id": str(person.id),
                "username": person.login_name,
                "role": person.role,
                "is_active": person.is_active,
                "device_user_id": person.biometric_ref,
                "work_start": _time_text(hours[0]),
                "work_end": _time_text(hours[1]),
                "days_present": sum(1 for d in values if d["status"] in PRESENT_STATUSES),
                "worked_seconds": sum(d["worked_seconds"] for d in values),
                "break_seconds": sum(d["break_seconds"] for d in values),
                "open_shifts": counts["open"],
                "missed_punches": counts["missed"],
                "half_days": sum(1 for d in values if d["status"] == "half_day"),
                "absent_days": sum(1 for d in values if d["status"] == "absent"),
                "late_days": sum(1 for d in values if d["late_minutes"]),
                "early_days": sum(1 for d in values if d["early_minutes"]),
                "days": days,
            }
        )

    def total(key: str) -> int:
        return sum(r[key] for r in rows)

    return {
        "from": date_from.isoformat(),
        "to": date_to.isoformat(),
        "timezone": str(tz),
        "today": today.isoformat(),
        "rules": rules.as_dict(),
        "days": [d.isoformat() for d in dates],
        "staff": rows,
        "totals": {
            "staff_count": len(rows),
            "days_present": total("days_present"),
            "worked_seconds": total("worked_seconds"),
            "half_days": total("half_days"),
            "absent_days": total("absent_days"),
            "late_days": total("late_days"),
            "early_days": total("early_days"),
            "missed_punches": total("missed_punches"),
            "break_seconds": total("break_seconds"),
        },
    }


# ---------------------------------------------------------------------------
# CSV (export=daily|summary)
# ---------------------------------------------------------------------------


def csv_cell(value) -> str:
    """Text for one CSV cell; a leading ``= + - @`` (or tab / CR) gets a ``'`` so a
    spreadsheet never runs it as a formula (CSV injection)."""
    text = "" if value is None else str(value)
    return f"'{text}" if text.startswith(_CSV_INJECTION_LEAD) else text


def hours(seconds: int) -> str:
    """Decimal hours with 2 places: 27000 → ``7.50``."""
    return str((Decimal(int(seconds)) / Decimal(3600)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _role_label(role: str) -> str:
    return dict(User.Role.choices).get(role, role)


def _shift_text(person: dict) -> str:
    return f"{person['work_start']}-{person['work_end']}" if person["work_start"] and person["work_end"] else ""


def _day_notes(day: dict) -> str:
    notes = []
    if day["open"]:
        notes.append("Still clocked in")
    if day["missed_out"]:
        notes.append("Missed clock-out")
    if StaffShift.Source.BIOMETRIC in day["sources"]:
        notes.append("Fingerprint")
    if StaffShift.Source.MANUAL in day["sources"]:
        notes.append("POS")
    if StaffShift.Source.ADMIN in day["sources"]:
        notes.append("Added by admin")
    if StaffShift.Source.REQUEST in day["sources"]:
        notes.append("Request")
    if any(e["edited"] for e in day.get("entries", [])):
        notes.append("Edited")
    return "; ".join(notes)


def _punches_text(day: dict) -> str:
    """``09:02 in (Fingerprint); 02:00 out (Fingerprint, next day)``."""
    parts = []
    for p in day["punches"]:
        where = SOURCE_LABELS.get(p["source"], p["source"])
        parts.append(f"{p['time']} {p['kind']} ({where}{', next day' if p['next_day'] else ''})")
    return "; ".join(parts)


def _blank_if_none(value):
    return "" if value is None else value


def _csv_bytes(header: list[str], rows: list[list]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)  # RFC 4180 quoting, CRLF line ends
    writer.writerow(header)
    for row in rows:
        writer.writerow([csv_cell(v) for v in row])
    # UTF-8 BOM so Excel opens Malayalam names correctly.
    return ("﻿" + buf.getvalue()).encode("utf-8")


def daily_csv(report: dict) -> bytes:
    """One row per staff per date, except upcoming / not-joined dates."""
    rows = []
    for person in report["staff"]:
        shift = _shift_text(person)
        for day_key, day in person["days"].items():
            if day["status"] in CSV_SKIP_STATUSES:
                continue
            rows.append(
                [
                    day_key,
                    person["username"],
                    _role_label(person["role"]),
                    person["device_user_id"],
                    STATUS_LABELS[day["status"]],
                    shift,
                    _blank_if_none(day["first_in"]),
                    _blank_if_none(day["last_out"]),
                    hours(day["worked_seconds"]),
                    hours(day["break_seconds"]),
                    hours(day["total_seconds"]) if day["total_seconds"] is not None else "",
                    _blank_if_none(day["late_minutes"]),
                    _blank_if_none(day["early_minutes"]),
                    _punches_text(day),
                    _day_notes(day),
                ]
            )
    return _csv_bytes(DAILY_HEADER, rows)


def summary_csv(report: dict) -> bytes:
    keys = ("days_present", "half_days", "absent_days", "late_days", "early_days")
    rows = []
    for person in report["staff"]:
        rows.append(
            [
                person["username"],
                _role_label(person["role"]),
                person["device_user_id"],
                _shift_text(person),
                *(person[k] for k in keys),
                hours(person["worked_seconds"]),
                hours(person["break_seconds"]),
                person["open_shifts"],
                person["missed_punches"],
            ]
        )
    staff = report["staff"]
    rows.append(
        [
            "Total", "", "", "",
            *(sum(p[k] for p in staff) for k in keys),
            hours(sum(p["worked_seconds"] for p in staff)),
            hours(sum(p["break_seconds"] for p in staff)),
            sum(p["open_shifts"] for p in staff),
            sum(p["missed_punches"] for p in staff),
        ]
    )
    return _csv_bytes(SUMMARY_HEADER, rows)


def csv_filename(report: dict, export: str) -> str:
    suffix = "-summary" if export == "summary" else ""
    return f"attendance-{report['from']}-to-{report['to']}{suffix}.csv"
