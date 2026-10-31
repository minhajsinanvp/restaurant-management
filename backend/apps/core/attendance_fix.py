"""Attendance fixes — staff-shifts.md § Staff app attendance, requests and admin fixes.

The owner / manager adds, changes, removes and puts back a person's shifts; a staff member asks
for an add or a remove and the owner / manager approves it. Removing only hides a shift
(``StaffShift.removed_at``); nothing here deletes a row or touches the machine's punch log.
HTTP lives in ``attendance_views``.
"""
from __future__ import annotations

import re
import uuid
from datetime import date, datetime, time, timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.core.models import AttendanceRequest, Branch, StaffShift, Tenant, User
from apps.core.shift_services import AUTO_CLOSE_NOTE, _tenant_tz

SHIFTS_FEATURE = "staff.shifts"
BIOMETRIC_FEATURE = "hr.biometric"
REQUEST_DAYS = 7  # staff may ask about today and the 7 days before (the days the app shows)
MY_REQUESTS = 20
FUTURE_SLACK = timedelta(minutes=1)
REPLACED_REASON = "Replaced by fixed attendance"
_HHMM = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


class FixError(ValueError):
    """Refused fix → error envelope with ``code`` and ``http_status``."""

    code = "validation_error"
    http_status = 400


class Overlap(FixError):
    code = "shift_overlap"
    http_status = 409


class Closed(FixError):
    code = "request_closed"
    http_status = 409


class NotFound(FixError):
    code = "not_found"
    http_status = 404


# ---------------------------------------------------------------------------
# Switches and input
# ---------------------------------------------------------------------------


def attendance_on(tenant: Tenant) -> bool:
    """POS clock in (Shifts) or the fingerprint machine is on for the shop."""
    return tenant.has_feature(SHIFTS_FEATURE) or tenant.has_feature(BIOMETRIC_FEATURE)


def staff_app_on(tenant: Tenant) -> bool:
    """Superadmin's "Show attendance in staff app" switch, and attendance is on."""
    return bool(tenant.staff_app_attendance) and attendance_on(tenant)


def shop_today(tenant: Tenant) -> date:
    return timezone.now().astimezone(_tenant_tz(tenant)).date()


def clean_reason(raw) -> str:
    text = " ".join(str(raw or "").split())
    if len(text) < 3:
        raise FixError("Give a reason (at least 3 characters)")
    if len(text) > 255:
        raise FixError("Reason: 255 characters at most")
    return text


def _is_uuid(raw) -> bool:
    try:
        uuid.UUID(str(raw))
    except (TypeError, ValueError):
        return False
    return True


def clean_note(raw) -> str:
    return " ".join(str(raw or "").split())[:255]


def parse_day(raw) -> date:
    try:
        return date.fromisoformat(str(raw or "").strip())
    except ValueError:
        raise FixError("Date must be YYYY-MM-DD") from None


def _parse_hhmm(raw, label: str) -> time:
    match = _HHMM.match(str(raw or "").strip())
    if not match:
        raise FixError(f"{label} must be HH:MM")
    return time(int(match.group(1)), int(match.group(2)))


def shift_times(
    tenant: Tenant, day: date, in_raw, out_raw, *, allow_open: bool = False
) -> tuple[datetime, datetime | None]:
    """Shop-local ``HH:MM`` on ``day`` → aware datetimes. An out time earlier than the in time
    is the next day (22:00 → 02:00). ``out_raw`` empty = still in (``allow_open`` only, today)."""
    tz = _tenant_tz(tenant)
    t_in = _parse_hhmm(in_raw, "In time")
    start = datetime.combine(day, t_in, tzinfo=tz)
    end = None
    if out_raw in (None, ""):
        if not allow_open:
            raise FixError("Out time is required")
        if day != shop_today(tenant):
            raise FixError("Only today's shift can be left without an out time")
    else:
        t_out = _parse_hhmm(out_raw, "Out time")
        if t_out == t_in:
            raise FixError("Out time must be different from in time")
        end_day = day if t_out > t_in else day + timedelta(days=1)
        end = datetime.combine(end_day, t_out, tzinfo=tz)
    now = timezone.now()
    if start > now + FUTURE_SLACK:
        raise FixError("In time is in the future")
    if end is not None and end > now + FUTURE_SLACK:
        raise FixError("Out time is in the future")
    return start, end


# ---------------------------------------------------------------------------
# Overlap
# ---------------------------------------------------------------------------


def _zero_length(shift: StaffShift) -> bool:
    """A missed clock-out (auto-closed at its own start) or in = out: adds no time."""
    return shift.clocked_out_at is not None and shift.clocked_out_at <= shift.clocked_in_at


def _span(start: datetime, end: datetime | None, tz) -> str:
    a = start.astimezone(tz)
    if end is None:
        return f"{a:%d %b} {a:%H:%M}–still in"
    return f"{a:%d %b} {a:%H:%M}–{end.astimezone(tz):%H:%M}"


def _check_overlap(
    *, tenant: Tenant, user: User, start: datetime, end: datetime | None, exclude_id=None, mine: bool = False
) -> list[StaffShift]:
    """Raise ``Overlap`` when start..end clashes with another of the person's shifts; return
    the zero-length ones that start inside it (to be replaced)."""
    qs = StaffShift.objects.for_tenant(tenant).filter(user=user)
    if exclude_id is not None:
        qs = qs.exclude(pk=exclude_id)
    if end is not None:
        qs = qs.filter(clocked_in_at__lt=end)
    qs = qs.filter(Q(clocked_out_at__isnull=True) | Q(clocked_out_at__gte=start))
    replace = []
    tz = _tenant_tz(tenant)
    for shift in qs.order_by("clocked_in_at"):
        if _zero_length(shift):
            if shift.clocked_in_at >= start:
                replace.append(shift)
            continue
        ends_after_start = shift.clocked_out_at is None or shift.clocked_out_at > start
        starts_before_end = end is None or shift.clocked_in_at < end
        if ends_after_start and starts_before_end:
            whose = "your" if mine else f"{user.login_name}'s"
            raise Overlap(f"Clashes with {whose} shift {_span(shift.clocked_in_at, shift.clocked_out_at, tz)}")
    return replace


def _lock_person(user: User) -> None:
    """Row lock per person (as the fingerprint toggle does): two fixes can't both pass the
    overlap check."""
    User.objects.select_for_update().filter(pk=user.pk).first()


def _hide(shifts: list[StaffShift], *, actor: User | None, reason: str) -> None:
    now = timezone.now()
    for shift in shifts:
        shift.removed_at = now
        shift.removed_by = actor
        shift.remove_reason = reason[:255]
        shift.save(update_fields=["removed_at", "removed_by", "remove_reason", "updated_at"])


def _without_auto_close(note: str) -> str:
    return "\n".join(line for line in (note or "").splitlines() if line.strip() != AUTO_CLOSE_NOTE).strip()


def _times(shift_or_start, end=None, *, tz) -> dict:
    """Audit payload times: date / in / out as the shop reads them."""
    if isinstance(shift_or_start, StaffShift):
        start, end = shift_or_start.clocked_in_at, shift_or_start.clocked_out_at
    else:
        start = shift_or_start
    a = start.astimezone(tz)
    return {
        "date": a.date().isoformat(),
        "in": a.strftime("%H:%M"),
        "out": end.astimezone(tz).strftime("%H:%M") if end is not None else None,
    }


def _audit(action: str, *, tenant: Tenant, actor: User | None, person: User, request_id: str, payload: dict):
    from apps.audit.services import record_audit

    record_audit(
        action=action,
        tenant=tenant,
        actor=actor,
        object_type="user",
        object_id=str(person.id),
        request_id=request_id or "",
        payload=payload,
    )


def _create_shift(
    *, tenant: Tenant, user: User, start: datetime, end: datetime | None, source: str, note: str,
    actor: User | None, branch: Branch | None,
) -> tuple[StaffShift, list[StaffShift]]:
    from apps.core.branch_services import ensure_default_branch

    _lock_person(user)
    replace = _check_overlap(tenant=tenant, user=user, start=start, end=end)
    _hide(replace, actor=actor, reason=REPLACED_REASON)
    shift = StaffShift.objects.create(
        tenant=tenant,
        branch=branch or ensure_default_branch(tenant=tenant),
        user=user,
        clocked_in_at=start,
        clocked_out_at=end,
        source=source,
        note=note[:255],
    )
    return shift, replace


# ---------------------------------------------------------------------------
# Owner / manager fixes
# ---------------------------------------------------------------------------


def get_shift(tenant: Tenant, shift_id, *, removed: bool = False) -> StaffShift:
    qs = StaffShift.all_objects.for_tenant(tenant).select_related("user")
    qs = qs.filter(removed_at__isnull=not removed)
    shift = qs.filter(pk=shift_id).first()
    if shift is None:
        raise NotFound("Shift not found" if not removed else "No removed shift with that id")
    return shift


@transaction.atomic
def add_shift(
    *, tenant: Tenant, actor: User, user: User, day: date, in_time, out_time, reason, branch: Branch | None = None,
    request_id: str = "",
) -> StaffShift:
    if user.tenant_id != tenant.id:
        raise NotFound("Staff member not found")
    reason = clean_reason(reason)
    start, end = shift_times(tenant, day, in_time, out_time, allow_open=True)
    shift, replaced = _create_shift(
        tenant=tenant, user=user, start=start, end=end, source=StaffShift.Source.ADMIN, note=reason,
        actor=actor, branch=branch,
    )
    tz = _tenant_tz(tenant)
    _audit("staff.shift_add", tenant=tenant, actor=actor, person=user, request_id=request_id, payload={
        "shift_id": str(shift.id), **_times(shift, tz=tz), "reason": reason,
        "replaced": [str(s.id) for s in replaced],
    })
    return shift


@transaction.atomic
def edit_shift(
    *, tenant: Tenant, actor: User, shift_id, day: date, in_time, out_time, reason, request_id: str = ""
) -> StaffShift:
    reason = clean_reason(reason)
    shift = get_shift(tenant, shift_id)
    start, end = shift_times(tenant, day, in_time, out_time, allow_open=True)
    _lock_person(shift.user)
    replace = _check_overlap(tenant=tenant, user=shift.user, start=start, end=end, exclude_id=shift.id)
    _hide(replace, actor=actor, reason=REPLACED_REASON)
    tz = _tenant_tz(tenant)
    before = _times(shift, tz=tz)
    shift.clocked_in_at = start
    shift.clocked_out_at = end
    shift.note = _without_auto_close(shift.note)  # the out time is now a real one
    shift.edited_at = timezone.now()
    shift.edited_by = actor
    shift.save(update_fields=["clocked_in_at", "clocked_out_at", "note", "edited_at", "edited_by", "updated_at"])
    _audit("staff.shift_edit", tenant=tenant, actor=actor, person=shift.user, request_id=request_id, payload={
        "shift_id": str(shift.id), "source": shift.source, "before": before, "after": _times(shift, tz=tz),
        "reason": reason, "replaced": [str(s.id) for s in replace],
    })
    return shift


@transaction.atomic
def remove_shift(*, tenant: Tenant, actor: User, shift_id, reason, request_id: str = "") -> StaffShift:
    reason = clean_reason(reason)
    shift = get_shift(tenant, shift_id)
    _hide([shift], actor=actor, reason=reason)
    # A waiting "remove" request for this shift is done now.
    AttendanceRequest.objects.for_tenant(tenant).filter(
        shift=shift, kind=AttendanceRequest.Kind.REMOVE, status=AttendanceRequest.Status.WAITING
    ).update(
        status=AttendanceRequest.Status.APPROVED, decided_by=actor, decided_at=timezone.now(),
        decision_note="Removed in Admin", updated_at=timezone.now(),
    )
    _audit("staff.shift_remove", tenant=tenant, actor=actor, person=shift.user, request_id=request_id, payload={
        "shift_id": str(shift.id), "source": shift.source, **_times(shift, tz=_tenant_tz(tenant)), "reason": reason,
    })
    return shift


@transaction.atomic
def restore_shift(*, tenant: Tenant, actor: User, shift_id, request_id: str = "") -> StaffShift:
    shift = get_shift(tenant, shift_id, removed=True)
    _lock_person(shift.user)
    if not _zero_length(shift):
        _check_overlap(
            tenant=tenant, user=shift.user, start=shift.clocked_in_at, end=shift.clocked_out_at, exclude_id=shift.id
        )
    was = shift.remove_reason
    shift.removed_at = None
    shift.removed_by = None
    shift.remove_reason = ""
    shift.save(update_fields=["removed_at", "removed_by", "remove_reason", "updated_at"])
    _audit("staff.shift_restore", tenant=tenant, actor=actor, person=shift.user, request_id=request_id, payload={
        "shift_id": str(shift.id), "source": shift.source, **_times(shift, tz=_tenant_tz(tenant)),
        "removed_reason": was,
    })
    return shift


# ---------------------------------------------------------------------------
# Staff requests
# ---------------------------------------------------------------------------


def request_window(tenant: Tenant) -> tuple[date, date]:
    today = shop_today(tenant)
    return today - timedelta(days=REQUEST_DAYS), today


def _in_window(tenant: Tenant, day: date) -> None:
    first, today = request_window(tenant)
    if day < first or day > today:
        raise FixError(f"You can ask only about today and the {REQUEST_DAYS} days before")


@transaction.atomic
def create_request(
    *, tenant: Tenant, user: User, data: dict, branch: Branch | None = None, request_id: str = ""
) -> AttendanceRequest:
    kind = str(data.get("kind") or "")
    reason = clean_reason(data.get("reason"))
    tz = _tenant_tz(tenant)
    waiting = AttendanceRequest.objects.for_tenant(tenant).filter(user=user, status=AttendanceRequest.Status.WAITING)
    if kind == AttendanceRequest.Kind.ADD:
        day = parse_day(data.get("date"))
        _in_window(tenant, day)
        start, end = shift_times(tenant, day, data.get("in_time"), data.get("out_time"))
        _lock_person(user)
        _check_overlap(tenant=tenant, user=user, start=start, end=end, mine=True)
        if waiting.filter(kind=kind, clock_in_at__lt=end, clock_out_at__gt=start).exists():
            raise FixError("You already asked for these times")
        req = AttendanceRequest.objects.create(
            tenant=tenant, user=user, branch=branch, kind=kind, date=day, clock_in_at=start, clock_out_at=end,
            reason=reason,
        )
    elif kind == AttendanceRequest.Kind.REMOVE:
        shift_id = data.get("shift_id")
        shift = (
            StaffShift.objects.for_tenant(tenant).filter(user=user, pk=shift_id).first()
            if _is_uuid(shift_id) else None
        )
        if shift is None:
            raise NotFound("Shift not found")
        day = shift.clocked_in_at.astimezone(tz).date()
        _in_window(tenant, day)
        if waiting.filter(kind=kind, shift=shift).exists():
            raise FixError("You already asked to remove this shift")
        req = AttendanceRequest.objects.create(
            tenant=tenant, user=user, branch=branch, kind=kind, date=day, clock_in_at=shift.clocked_in_at,
            clock_out_at=shift.clocked_out_at, shift=shift, reason=reason,
        )
    else:
        raise FixError("kind must be add or remove")
    _audit("staff.attendance_request", tenant=tenant, actor=user, person=user, request_id=request_id, payload={
        "request_id": str(req.id), "kind": kind, **_times(req.clock_in_at, req.clock_out_at, tz=tz), "reason": reason,
    })
    return req


def _waiting_request(tenant: Tenant, request_pk) -> AttendanceRequest:
    req = (
        AttendanceRequest.objects.for_tenant(tenant).select_for_update().filter(pk=request_pk).first()
        if _is_uuid(request_pk) else None
    )
    if req is None:
        raise NotFound("Request not found")
    if req.status != AttendanceRequest.Status.WAITING:
        raise Closed(f"This request is already {req.status}")
    return req


def _decide(req: AttendanceRequest, *, status: str, actor: User, note: str) -> None:
    req.status = status
    req.decided_by = actor
    req.decided_at = timezone.now()
    req.decision_note = note
    req.save(update_fields=["status", "decided_by", "decided_at", "decision_note", "shift", "updated_at"])


def _request_payload(req: AttendanceRequest, tz, **extra) -> dict:
    return {"request_id": str(req.id), "kind": req.kind, **_times(req.clock_in_at, req.clock_out_at, tz=tz),
            "reason": req.reason, **extra}


@transaction.atomic
def cancel_request(*, tenant: Tenant, user: User, request_pk, request_id: str = "") -> AttendanceRequest:
    req = _waiting_request(tenant, request_pk)
    if req.user_id != user.id:
        raise NotFound("Request not found")
    _decide(req, status=AttendanceRequest.Status.CANCELLED, actor=user, note="")
    _audit("staff.attendance_request_cancel", tenant=tenant, actor=user, person=user, request_id=request_id,
           payload=_request_payload(req, _tenant_tz(tenant)))
    return req


@transaction.atomic
def approve_request(*, tenant: Tenant, actor: User, request_pk, note="", request_id: str = "") -> AttendanceRequest:
    req = _waiting_request(tenant, request_pk)
    note = clean_note(note)
    person = req.user
    replaced: list[StaffShift] = []
    if req.kind == AttendanceRequest.Kind.ADD:
        req.shift, replaced = _create_shift(
            tenant=tenant, user=person, start=req.clock_in_at, end=req.clock_out_at,
            source=StaffShift.Source.REQUEST, note=f"Request: {req.reason}", actor=actor, branch=req.branch,
        )
    else:
        shift = StaffShift.objects.for_tenant(tenant).filter(pk=req.shift_id).first() if req.shift_id else None
        if shift is not None:  # already gone (removed in Admin) → nothing left to do
            _hide([shift], actor=actor, reason=f"Request: {req.reason}")
    _decide(req, status=AttendanceRequest.Status.APPROVED, actor=actor, note=note)
    _audit("staff.attendance_request_approve", tenant=tenant, actor=actor, person=person, request_id=request_id,
           payload=_request_payload(req, _tenant_tz(tenant), shift_id=str(req.shift_id) if req.shift_id else None,
                                    note=note, replaced=[str(s.id) for s in replaced]))
    return req


@transaction.atomic
def reject_request(*, tenant: Tenant, actor: User, request_pk, note="", request_id: str = "") -> AttendanceRequest:
    req = _waiting_request(tenant, request_pk)
    note = clean_note(note)
    _decide(req, status=AttendanceRequest.Status.REJECTED, actor=actor, note=note)
    _audit("staff.attendance_request_reject", tenant=tenant, actor=actor, person=req.user, request_id=request_id,
           payload=_request_payload(req, _tenant_tz(tenant), note=note))
    return req


# ---------------------------------------------------------------------------
# Read
# ---------------------------------------------------------------------------


def request_row(req: AttendanceRequest, tz) -> dict:
    """``AttendanceRequestRow`` (needs ``user`` and ``decided_by`` selected)."""
    from rest_framework.fields import DateTimeField

    dt = DateTimeField().to_representation
    cin = req.clock_in_at.astimezone(tz)
    cout = req.clock_out_at.astimezone(tz) if req.clock_out_at else None
    return {
        "id": str(req.id),
        "user_id": str(req.user_id),
        "username": req.user.login_name,
        "role": req.user.role,
        "kind": req.kind,
        "status": req.status,
        "date": req.date.isoformat(),
        "in_time": cin.strftime("%H:%M"),
        "out_time": cout.strftime("%H:%M") if cout else None,
        "out_next_day": bool(cout and cout.date() > req.date),
        "shift_id": str(req.shift_id) if req.shift_id else None,
        "reason": req.reason,
        "created_at": dt(req.created_at),
        "decided_by_name": req.decided_by.login_name if req.decided_by_id else None,
        "decided_at": dt(req.decided_at) if req.decided_at else None,
        "decision_note": req.decision_note,
    }


def my_days(*, tenant: Tenant, user: User) -> dict:
    """``MyAttendance``: today first, then the 7 days before, plus my newest requests."""
    from apps.core import shift_report

    first, today = request_window(tenant)
    tz = _tenant_tz(tenant)
    report = shift_report.build_report(tenant=tenant, date_from=first, date_to=today, user=user, today=today)
    days = sorted(report["staff"][0]["days"].values(), key=lambda d: d["date"], reverse=True)
    requests = (
        AttendanceRequest.objects.for_tenant(tenant)
        .filter(user=user)
        .select_related("user", "decided_by")
        .order_by("-created_at")[:MY_REQUESTS]
    )
    return {
        "enabled": True,
        "timezone": str(tz),
        "today": today.isoformat(),
        "request_from": first.isoformat(),
        "days": days,
        "requests": [request_row(r, tz) for r in requests],
    }
