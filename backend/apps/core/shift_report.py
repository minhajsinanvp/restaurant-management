"""Attendance report: who worked which days and how many hours — docs/v2/types/staff-shifts.md
§ Attendance report.

Pure computation over ``StaffShift`` rows of both sources (POS clock in/out and fingerprint);
HTTP lives in ``shift_views.AttendanceReportView``. Nothing here imports the biometric app.
"""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Q

from apps.core.models import Branch, StaffShift, Tenant, User
from apps.core.shift_services import AUTO_CLOSE_NOTE, _tenant_tz

MAX_REPORT_DAYS = 31
EXPORTS = ("daily", "summary")
SOURCE_ORDER = (StaffShift.Source.MANUAL, StaffShift.Source.BIOMETRIC)
_CSV_INJECTION_LEAD = ("=", "+", "-", "@", "\t", "\r")

DAILY_HEADER = ["Date", "Staff", "Role", "Device ID", "First in", "Last out", "Hours", "Shifts", "Notes"]
SUMMARY_HEADER = ["Staff", "Role", "Device ID", "Days present", "Hours", "Open shifts", "Missed clock-outs"]


class ReportError(ValueError):
    """Bad report request → 400 ``validation_error``."""


def parse_range(from_raw: str | None, to_raw: str | None) -> tuple[date, date]:
    """``from`` / ``to`` shop dates: both required, ``to ≥ from``, at most 31 dates."""
    if not from_raw or not to_raw:
        raise ReportError("from and to dates are required (YYYY-MM-DD)")
    try:
        date_from = date.fromisoformat(from_raw.strip())
        date_to = date.fromisoformat(to_raw.strip())
    except ValueError:
        raise ReportError("Dates must be YYYY-MM-DD") from None
    if date_to < date_from:
        raise ReportError("to must be on or after from")
    if (date_to - date_from).days + 1 > MAX_REPORT_DAYS:
        raise ReportError(f"Date range max {MAX_REPORT_DAYS} days")
    return date_from, date_to


def is_auto_closed(shift: StaffShift) -> bool:
    """Closed by the biometric rule at its own start time (no clock-out punch)."""
    return shift.clocked_out_at is not None and AUTO_CLOSE_NOTE in (shift.note or "")


def _hhmm(value: datetime, tz) -> str:
    return value.astimezone(tz).strftime("%H:%M")


def build_report(
    *,
    tenant: Tenant,
    date_from: date,
    date_to: date,
    user: User | None = None,
    branch: Branch | None = None,
) -> dict:
    """``AttendanceReport`` for the shop. ``user`` / ``branch`` must already belong to ``tenant``."""
    if user is not None and user.tenant_id != tenant.id:
        raise ReportError("Staff member not found")
    if branch is not None and branch.tenant_id != tenant.id:
        raise ReportError("Branch not found")
    tz = _tenant_tz(tenant)
    start = datetime.combine(date_from, time.min, tzinfo=tz)
    end = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=tz)

    shifts = StaffShift.objects.for_tenant(tenant).filter(clocked_in_at__gte=start, clocked_in_at__lt=end)
    if branch is not None:
        shifts = shifts.filter(branch=branch)
    if user is not None:
        shifts = shifts.filter(user=user)
    shifts = list(
        shifts.order_by("clocked_in_at").only(
            "id", "user_id", "clocked_in_at", "clocked_out_at", "source", "note"
        )
    )

    # Every active staff member (absent people show 0 days) + inactive ones who worked.
    if user is not None:
        staff = [user]
    else:
        worked_ids = {s.user_id for s in shifts}
        staff = list(
            User.objects.filter(tenant=tenant)
            .filter(Q(is_active=True) | Q(pk__in=worked_ids))
            .order_by("login_name")
        )

    # (user_id, date) → working day accumulator
    acc: dict[tuple, dict] = {}
    for shift in shifts:
        key = (shift.user_id, shift.clocked_in_at.astimezone(tz).date().isoformat())
        day = acc.setdefault(
            key,
            {"first_in": shift.clocked_in_at, "last_out": None, "worked": 0, "shifts": 0,
             "open": 0, "missed": 0, "sources": set()},
        )
        day["shifts"] += 1
        day["sources"].add(shift.source)
        day["first_in"] = min(day["first_in"], shift.clocked_in_at)
        if shift.clocked_out_at is None:
            day["open"] += 1
        elif is_auto_closed(shift):
            day["missed"] += 1
        else:
            day["worked"] += max(0, int((shift.clocked_out_at - shift.clocked_in_at).total_seconds()))
            if day["last_out"] is None or shift.clocked_out_at > day["last_out"]:
                day["last_out"] = shift.clocked_out_at

    by_user: dict = {}
    for (user_id, day_key), day in sorted(acc.items(), key=lambda item: item[0][1]):
        by_user.setdefault(user_id, []).append((day_key, day))

    rows = []
    for person in staff:
        days: dict[str, dict] = {}
        open_shifts = missed = worked = 0
        for day_key, day in by_user.get(person.id, []):
            open_shifts += day["open"]
            missed += day["missed"]
            worked += day["worked"]
            days[day_key] = {
                "first_in": _hhmm(day["first_in"], tz),
                # null while a shift is still open, or when no shift that day had a real clock-out
                "last_out": _hhmm(day["last_out"], tz) if day["last_out"] and not day["open"] else None,
                "worked_seconds": day["worked"],
                "shifts": day["shifts"],
                "open": bool(day["open"]),
                "missed_out": bool(day["missed"]),
                "sources": [s for s in SOURCE_ORDER if s in day["sources"]],
            }
        rows.append(
            {
                "user_id": str(person.id),
                "username": person.login_name,
                "role": person.role,
                "is_active": person.is_active,
                "device_user_id": person.biometric_ref,
                "days_present": len(days),
                "worked_seconds": worked,
                "open_shifts": open_shifts,
                "missed_punches": missed,
                "days": days,
            }
        )

    span = (date_to - date_from).days + 1
    return {
        "from": date_from.isoformat(),
        "to": date_to.isoformat(),
        "timezone": str(tz),
        "days": [(date_from + timedelta(days=i)).isoformat() for i in range(span)],
        "staff": rows,
        "totals": {
            "staff_count": len(rows),
            "days_present": sum(r["days_present"] for r in rows),
            "worked_seconds": sum(r["worked_seconds"] for r in rows),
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
    return "; ".join(notes)


def _csv_bytes(header: list[str], rows: list[list]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)  # RFC 4180 quoting, CRLF line ends
    writer.writerow(header)
    for row in rows:
        writer.writerow([csv_cell(v) for v in row])
    # UTF-8 BOM so Excel opens Malayalam names correctly.
    return ("﻿" + buf.getvalue()).encode("utf-8")


def daily_csv(report: dict) -> bytes:
    rows = []
    for person in report["staff"]:
        for day_key, day in person["days"].items():
            rows.append(
                [
                    day_key,
                    person["username"],
                    _role_label(person["role"]),
                    person["device_user_id"],
                    day["first_in"],
                    day["last_out"] or "",
                    hours(day["worked_seconds"]),
                    day["shifts"],
                    _day_notes(day),
                ]
            )
    return _csv_bytes(DAILY_HEADER, rows)


def summary_csv(report: dict) -> bytes:
    rows = []
    totals = {"days": 0, "seconds": 0, "open": 0, "missed": 0}
    for person in report["staff"]:
        rows.append(
            [
                person["username"],
                _role_label(person["role"]),
                person["device_user_id"],
                person["days_present"],
                hours(person["worked_seconds"]),
                person["open_shifts"],
                person["missed_punches"],
            ]
        )
        totals["days"] += person["days_present"]
        totals["seconds"] += person["worked_seconds"]
        totals["open"] += person["open_shifts"]
        totals["missed"] += person["missed_punches"]
    rows.append(["Total", "", "", totals["days"], hours(totals["seconds"]), totals["open"], totals["missed"]])
    return _csv_bytes(SUMMARY_HEADER, rows)


def csv_filename(report: dict, export: str) -> str:
    suffix = "-summary" if export == "summary" else ""
    return f"attendance-{report['from']}-to-{report['to']}{suffix}.csv"
