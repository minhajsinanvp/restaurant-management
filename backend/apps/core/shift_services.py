"""Staff shift clock-in / out — docs/v2/types/staff-shifts.md."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from apps.core.models import Branch, StaffShift, Tenant, User

# Note on a shift the biometric toggle rule closed at its own start time (no clock-out punch).
# Lives here (not in apps.biometric) so the attendance report can read it without importing
# the biometric app — staff-shifts.md § Attendance report, biometric.md § Rules.
AUTO_CLOSE_NOTE = "Auto-closed: no clock-out punch"


def _tenant_tz(tenant: Tenant):
    try:
        return ZoneInfo(tenant.timezone or "Asia/Kolkata")
    except Exception:
        return ZoneInfo("Asia/Kolkata")


def get_open_shift(*, tenant: Tenant, user: User) -> StaffShift | None:
    return (
        StaffShift.objects.for_tenant(tenant)
        .filter(user=user, clocked_out_at__isnull=True)
        .order_by("-clocked_in_at")
        .first()
    )


@transaction.atomic
def clock_in(
    *,
    tenant: Tenant,
    user: User,
    note: str = "",
    source: str = StaffShift.Source.MANUAL,
    at: datetime | None = None,
    branch: Branch | None = None,
) -> StaffShift:
    from apps.core.branch_services import ensure_default_branch

    if user.tenant_id != tenant.id:
        raise ValueError("User tenant mismatch")
    if not user.is_active:
        raise ValueError("Inactive user cannot clock in")
    if get_open_shift(tenant=tenant, user=user):
        raise ValueError("Already clocked in — clock out first")
    branch = branch or ensure_default_branch(tenant=tenant)
    return StaffShift.objects.create(
        tenant=tenant,
        branch=branch,
        user=user,
        clocked_in_at=at or timezone.now(),
        source=source,
        note=(note or "").strip()[:255],
    )


@transaction.atomic
def clock_out(
    *,
    tenant: Tenant,
    user: User,
    note: str = "",
    at: datetime | None = None,
) -> StaffShift:
    if user.tenant_id != tenant.id:
        raise ValueError("User tenant mismatch")
    shift = get_open_shift(tenant=tenant, user=user)
    if shift is None:
        raise ValueError("No open shift to clock out")
    shift.clocked_out_at = at or timezone.now()
    if note:
        extra = note.strip()[:255]
        shift.note = f"{shift.note}\n{extra}".strip() if shift.note else extra
    shift.save(update_fields=["clocked_out_at", "note", "updated_at"])
    return shift


def list_shifts(
    *,
    tenant: Tenant,
    user: User | None = None,
    open_only: bool = False,
    date_from: date | None = None,
    date_to: date | None = None,
    removed: bool = False,
) -> QuerySet[StaffShift]:
    """``removed`` = only shifts that were removed (hidden), else only the ones that count."""
    if removed:
        qs = StaffShift.all_objects.for_tenant(tenant).filter(removed_at__isnull=False)
        qs = qs.select_related("user", "removed_by")
    else:
        qs = StaffShift.objects.for_tenant(tenant).select_related("user")
    if user is not None:
        qs = qs.filter(user=user)
    if open_only:
        qs = qs.filter(clocked_out_at__isnull=True)
    if date_from or date_to:
        tz = _tenant_tz(tenant)
        if date_from and date_to and (date_to - date_from).days > 31:
            raise ValueError("Date range max 31 days")
        if date_from:
            start = datetime.combine(date_from, time.min, tzinfo=tz)
            qs = qs.filter(clocked_in_at__gte=start)
        if date_to:
            end = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=tz)
            qs = qs.filter(clocked_in_at__lt=end)
    return qs.order_by("-clocked_in_at")


def shift_duration_seconds(shift: StaffShift) -> int | None:
    if shift.clocked_out_at is None:
        return None
    delta = shift.clocked_out_at - shift.clocked_in_at
    return max(0, int(delta.total_seconds()))
