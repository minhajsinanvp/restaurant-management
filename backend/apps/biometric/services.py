"""Vendor-neutral core: devices, punches → shifts, commands — docs/v2/types/biometric.md."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.biometric.config import default_profile, effective_settings
from apps.biometric.drivers import get_driver
from apps.biometric.drivers.base import DEVICE_USER_ID_RE, Punch
from apps.biometric.models import (
    AttendanceDevice,
    AttendanceEvent,
    AttendanceSettings,
    DeviceCommand,
    DeviceUser,
    StaffBiometricConsent,
    StaffWorkHours,
)
from apps.core.models import Branch, StaffShift, Tenant, User
from apps.core.shift_services import AUTO_CLOSE_NOTE, clock_in, clock_out, get_open_shift

logger = logging.getLogger(__name__)

FEATURE_KEY = "hr.biometric"
SERIAL_RE = re.compile(r"^[A-Za-z0-9_-]{4,40}$")
FUTURE_SLACK = timedelta(minutes=10)
PROCESS_BATCH = 5000

Status = AttendanceEvent.Status


class DeviceRejected(Exception):
    """The device may not send data (unknown, pending, disabled, shop without the feature)."""

    def __init__(self, reason: str, device: AttendanceDevice | None = None):
        super().__init__(reason)
        self.reason = reason
        self.device = device


class SerialTaken(ValueError):
    pass


class DeviceIdTaken(ValueError):
    pass


class ConsentRequired(ValueError):
    """A device ID needs the staff member's recorded consent (biometric.md § Staff consent)."""


CONSENT_REQUIRED_MESSAGE = "Tick that the staff member agreed to use their fingerprint"
CONSENT_FALSE_WITH_ID_MESSAGE = "A device ID needs the staff member's consent — clear the ID to withdraw it"


def normalize_serial(raw) -> str | None:
    serial = (raw or "").strip().upper()
    return serial if SERIAL_RE.match(serial) else None


def shop_tz(tenant: Tenant) -> ZoneInfo:
    try:
        return ZoneInfo(tenant.timezone or "Asia/Kolkata")
    except Exception:
        return ZoneInfo("Asia/Kolkata")


def get_attendance_settings(tenant: Tenant) -> AttendanceSettings:
    obj, _ = AttendanceSettings.objects.get_or_create(tenant=tenant)
    return obj


def is_online(device: AttendanceDevice, cfg: dict | None = None) -> bool:
    if device.last_seen_at is None:
        return False
    window = int((cfg or effective_settings(device)).get("online_window_seconds") or 600)
    return (timezone.now() - device.last_seen_at).total_seconds() <= window


# ---------------------------------------------------------------------------
# Device identity (every /iclock/ request)
# ---------------------------------------------------------------------------


def resolve_device(serial: str, *, ip: str | None) -> AttendanceDevice:
    """Known, claimed, enabled device of a shop with ``hr.biometric`` — else DeviceRejected.

    An unknown serial is remembered as ``pending`` so a shop can claim it.
    """
    now = timezone.now()
    device = (
        AttendanceDevice.objects.select_related("tenant", "tenant__plan", "profile", "branch")
        .filter(serial_number=serial)
        .first()
    )
    if device is None:
        max_pending = int(getattr(settings, "BIOMETRIC_MAX_PENDING_DEVICES", 200))
        if AttendanceDevice.objects.filter(tenant__isnull=True).count() >= max_pending:
            raise DeviceRejected("not_registered")
        try:
            device = AttendanceDevice.objects.create(
                serial_number=serial,
                profile=default_profile(),
                last_seen_at=now,
                last_ip=ip,
            )
            logger.info("biometric_pending_device", extra={"serial": serial, "ip": ip})
        except IntegrityError:  # two first requests at once
            device = AttendanceDevice.objects.get(serial_number=serial)
        raise DeviceRejected("not_registered", device)

    AttendanceDevice.objects.filter(pk=device.pk).update(last_seen_at=now, last_ip=ip)
    device.last_seen_at, device.last_ip = now, ip
    if device.tenant_id is None or device.status == AttendanceDevice.Status.PENDING:
        raise DeviceRejected("not_registered", device)
    if device.status == AttendanceDevice.Status.DISABLED:
        raise DeviceRejected("disabled", device)
    if not device.tenant.has_feature(FEATURE_KEY):
        raise DeviceRejected("feature_off", device)
    return device


def update_info(device: AttendanceDevice, values: dict) -> None:
    values = {k: v for k, v in values.items() if v not in (None, "")}
    if values and any(device.info.get(k) != v for k, v in values.items()):
        device.info = {**device.info, **values}
        AttendanceDevice.objects.filter(pk=device.pk).update(info=device.info)


# ---------------------------------------------------------------------------
# Claim / release (shop admin)
# ---------------------------------------------------------------------------


@transaction.atomic
def claim_device(
    *,
    tenant: Tenant,
    serial: str,
    label: str = "",
    branch: Branch | None = None,
    actor: User | None = None,
) -> AttendanceDevice:
    serial_number = normalize_serial(serial)
    if not serial_number:
        raise ValueError("Enter the serial number shown in Menu → System Info → Device Info")
    device = AttendanceDevice.objects.select_for_update().filter(serial_number=serial_number).first()
    if device is not None and device.tenant_id is not None:
        if device.tenant_id == tenant.id:
            raise SerialTaken("This device is already added to your shop")
        raise SerialTaken("This serial number is registered to another shop")
    if device is None:
        device = AttendanceDevice(serial_number=serial_number, profile=default_profile())
    now = timezone.now()
    device.tenant = tenant
    device.branch = branch
    device.label = (label or "").strip()[:128]
    device.status = AttendanceDevice.Status.ACTIVE
    device.claimed_at = now
    device.apply_from = now
    device.att_stamp = ""
    device.op_stamp = ""
    device.save()
    queue_command(device, DeviceCommand.Kind.QUERY_USERS, actor=actor)
    return device


@transaction.atomic
def release_device(device: AttendanceDevice) -> None:
    """Back to ``pending``. The shop keeps its punches (device link cleared, serial kept)."""
    AttendanceEvent.objects.filter(device=device).update(device=None)
    DeviceUser.objects.filter(device=device).delete()
    DeviceCommand.objects.filter(device=device).delete()
    device.tenant = None
    device.branch = None
    device.label = ""
    device.status = AttendanceDevice.Status.PENDING
    device.claimed_at = None
    device.apply_from = None
    device.att_stamp = ""
    device.op_stamp = ""
    device.save()


# ---------------------------------------------------------------------------
# Punches
# ---------------------------------------------------------------------------


def ingest_punches(device: AttendanceDevice, punches: list[Punch], *, stamp: str | None = None) -> dict:
    """Store punches (duplicates ignored), save the upload cursor, then apply pending punches."""
    tz = shop_tz(device.tenant)
    events = [
        AttendanceEvent(
            tenant=device.tenant,
            device=device,
            device_serial=device.serial_number,
            device_user_id=p.device_user_id,
            punch_at=p.local_time.replace(tzinfo=tz),
            status_code=p.status_code,
            verify_code=p.verify_code,
            work_code=p.work_code,
            raw=p.raw,
        )
        for p in punches
    ]
    if events:
        AttendanceEvent.objects.bulk_create(events, ignore_conflicts=True, batch_size=500)
    updates: dict = {}
    if stamp:
        updates["att_stamp"] = stamp[:32]
    newest = max((e.punch_at for e in events), default=None)
    if newest and (device.last_punch_at is None or newest > device.last_punch_at):
        updates["last_punch_at"] = newest
    if updates:
        AttendanceDevice.objects.filter(pk=device.pk).update(**updates)
    result = process_pending(device.tenant)
    return {"received": len(events), **result}


def process_pending(tenant: Tenant) -> dict:
    """Apply the shop's pending punches, oldest first. Idempotent."""
    rules = get_attendance_settings(tenant)
    counts: dict[str, int] = {}
    ids = list(
        AttendanceEvent.objects.for_tenant(tenant)
        .filter(status=Status.PENDING)
        .order_by("punch_at", "created_at")
        .values_list("pk", flat=True)[:PROCESS_BATCH]
    )
    for pk in ids:
        status = _apply_event(pk, tenant=tenant, rules=rules)
        if status:
            counts[status] = counts.get(status, 0) + 1
    return {"processed": counts}


def _finish(ev: AttendanceEvent, status: str, *, detail: str = "", action: str = "", shift=None, user=None):
    ev.status = status
    ev.detail = detail[:255]
    ev.action = action
    ev.shift = shift
    ev.user = user
    ev.processed_at = timezone.now()
    ev.save(update_fields=["status", "detail", "action", "shift", "user", "processed_at", "updated_at"])
    return status


@transaction.atomic
def _apply_event(pk, *, tenant: Tenant, rules: AttendanceSettings) -> str | None:
    ev = (
        AttendanceEvent.objects.select_for_update(of=("self",))
        .select_related("device")
        .filter(pk=pk, status=Status.PENDING)
        .first()
    )
    if ev is None:  # handled by a concurrent request
        return None
    device = ev.device
    if ev.punch_at > timezone.now() + FUTURE_SLACK:
        return _finish(ev, Status.REJECTED, detail="Punch time is in the future — check the device clock")
    if device is not None and device.apply_from and ev.punch_at < device.apply_from:
        return _finish(ev, Status.HISTORY, detail="Before the device was added")
    # Row lock per person: two devices uploading at once can't both open a shift.
    user = (
        User.objects.select_for_update()
        .filter(tenant=tenant, biometric_ref=ev.device_user_id)
        .first()
    )
    if user is None:
        return _finish(ev, Status.UNLINKED)
    if not user.is_active:
        return _finish(ev, Status.REJECTED, detail="Staff member is inactive", user=user)
    return _apply_toggle(ev, user=user, tenant=tenant, rules=rules, branch=device.branch if device else None)


def _apply_toggle(ev, *, user: User, tenant: Tenant, rules: AttendanceSettings, branch) -> str:
    """Toggle rule: no open shift → clock in; open shift → clock out."""
    last = (
        AttendanceEvent.objects.for_tenant(tenant)
        .filter(user=user, status=Status.APPLIED)
        .order_by("-punch_at")
        .only("punch_at")
        .first()
    )
    latest_shift = StaffShift.objects.for_tenant(tenant).filter(user=user).order_by("-clocked_in_at").first()
    marks = [m for m in (
        last.punch_at if last else None,
        latest_shift.clocked_in_at if latest_shift else None,
        latest_shift.clocked_out_at if latest_shift else None,
    ) if m is not None]
    if marks and ev.punch_at < max(marks):
        return _finish(ev, Status.OUT_OF_ORDER, detail="Older than this person's last punch or shift", user=user)
    if last and (ev.punch_at - last.punch_at).total_seconds() < rules.double_tap_seconds:
        return _finish(ev, Status.DUPLICATE, user=user)

    open_shift = get_open_shift(tenant=tenant, user=user)
    if open_shift and ev.punch_at - open_shift.clocked_in_at > timedelta(hours=rules.max_shift_hours):
        open_shift.clocked_out_at = open_shift.clocked_in_at
        open_shift.note = f"{open_shift.note}\n{AUTO_CLOSE_NOTE}".strip() if open_shift.note else AUTO_CLOSE_NOTE
        open_shift.save(update_fields=["clocked_out_at", "note", "updated_at"])
        open_shift = None
    if open_shift:
        shift = clock_out(tenant=tenant, user=user, at=ev.punch_at)
        return _finish(ev, Status.APPLIED, action=AttendanceEvent.Action.OUT, shift=shift, user=user)
    shift = clock_in(
        tenant=tenant,
        user=user,
        source=StaffShift.Source.BIOMETRIC,
        at=ev.punch_at,
        branch=branch,
    )
    return _finish(ev, Status.APPLIED, action=AttendanceEvent.Action.IN, shift=shift, user=user)


# ---------------------------------------------------------------------------
# Staff device IDs
# ---------------------------------------------------------------------------


def set_device_user_id(*, tenant: Tenant, user: User, device_user_id: str) -> int:
    """Set (or clear with "") a staff member's device ID; replays their unlinked punches."""
    ref = (device_user_id or "").strip()
    if ref and not DEVICE_USER_ID_RE.match(ref):
        raise ValueError("Device ID: letters and digits only, up to 32")
    if user.tenant_id != tenant.id:
        raise ValueError("User tenant mismatch")
    with transaction.atomic():
        if ref and User.objects.filter(tenant=tenant, biometric_ref=ref).exclude(pk=user.pk).exists():
            raise DeviceIdTaken(f"Device ID {ref} is already used by another staff member")
        user.biometric_ref = ref
        try:
            user.save(update_fields=["biometric_ref"])
        except IntegrityError:
            raise DeviceIdTaken(f"Device ID {ref} is already used by another staff member") from None
        replayed = 0
        if ref:
            replayed = (
                AttendanceEvent.objects.for_tenant(tenant)
                .filter(status=Status.UNLINKED, device_user_id=ref)
                .update(status=Status.PENDING, detail="", processed_at=None)
            )
    if replayed:
        process_pending(tenant)
    return replayed


def consents_by_user(tenant: Tenant) -> dict:
    """``{user_id: StaffBiometricConsent}`` for the shop (active and withdrawn rows)."""
    return {c.user_id: c for c in StaffBiometricConsent.objects.for_tenant(tenant)}


def active_consent_at(consent: StaffBiometricConsent | None):
    return consent.given_at if consent is not None and consent.withdrawn_at is None else None


@dataclass(frozen=True)
class StaffBiometricResult:
    replayed: int
    consent: StaffBiometricConsent | None
    consent_change: str | None  # "given" | "withdrawn" | None


def update_staff_biometric(
    *,
    tenant: Tenant,
    user: User,
    device_user_id: str,
    consent: bool | None = None,
    actor: User | None = None,
) -> StaffBiometricResult:
    """``PUT staff/<id>/``: device ID + consent rules (biometric.md § Staff consent table).

    One transaction: a refused ID (taken / bad) records no consent. Punch processing never
    looks at consent, so staff linked before consent existed keep punching.
    """
    ref = (device_user_id or "").strip()
    if ref and not DEVICE_USER_ID_RE.match(ref):
        raise ValueError("Device ID: letters and digits only, up to 32")
    if user.tenant_id != tenant.id:
        raise ValueError("User tenant mismatch")
    if ref and consent is False:
        raise ValueError(CONSENT_FALSE_WITH_ID_MESSAGE)
    with transaction.atomic():
        # Lock the staff row: two saves at once (double tap) can't both create the 1:1 consent row.
        User.objects.select_for_update().filter(pk=user.pk, tenant=tenant).first()
        row = StaffBiometricConsent.objects.select_for_update().filter(tenant=tenant, user=user).first()
        active = row is not None and row.withdrawn_at is None
        change = None
        now = timezone.now()
        if consent is True and not active:
            if row is None:
                row = StaffBiometricConsent(tenant=tenant, user=user)
            row.given_at = now
            row.withdrawn_at = None
            row.recorded_by = actor
            row.save()
            change = "given"
        elif consent is False and active:  # only reachable with ref == ""
            row.withdrawn_at = now
            row.save(update_fields=["withdrawn_at", "updated_at"])
            change = "withdrawn"
        elif ref and not active:
            raise ConsentRequired(CONSENT_REQUIRED_MESSAGE)
        replayed = set_device_user_id(tenant=tenant, user=user, device_user_id=ref)
    return StaffBiometricResult(replayed=replayed, consent=row, consent_change=change)


def work_hours_by_user(tenant: Tenant) -> dict:
    """``{user_id: StaffWorkHours}`` — staff with their own shift times (biometric.md § Work hours)."""
    return {h.user_id: h for h in StaffWorkHours.objects.for_tenant(tenant)}


def set_staff_work_hours(*, tenant: Tenant, user: User, work_start, work_end) -> StaffWorkHours | None:
    """Own shift times for one staff member; both ``None`` deletes the row (shop default again).
    Callers validate the pair (both or neither, not equal). Not used by punch processing."""
    if user.tenant_id != tenant.id:
        raise ValueError("User tenant mismatch")
    with transaction.atomic():
        if work_start is None and work_end is None:
            StaffWorkHours.objects.filter(tenant=tenant, user=user).delete()
            return None
        row, _ = StaffWorkHours.objects.update_or_create(
            tenant=tenant, user=user, defaults={"work_start": work_start, "work_end": work_end}
        )
        return row


def upsert_device_users(device: AttendanceDevice, users: list[tuple[str, str]]) -> int:
    for pin, name in users:
        DeviceUser.objects.update_or_create(
            device=device, device_user_id=pin, defaults={"name": name}
        )
    return len(users)


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def queue_command(
    device: AttendanceDevice, kind: str, payload: dict | None = None, *, actor: User | None = None
) -> DeviceCommand:
    if kind not in DeviceCommand.Kind.values:
        raise ValueError(f"Unknown command '{kind}'")
    return DeviceCommand.objects.create(
        device=device, kind=kind, payload=payload or {}, created_by=actor
    )


def queue_push_staff(device: AttendanceDevice, *, actor: User | None = None) -> int:
    """One ``push_user`` per active staff member with a device ID (name only — no fingerprints)."""
    staff = User.objects.filter(tenant=device.tenant, is_active=True).exclude(biometric_ref="")
    count = 0
    for user in staff.order_by("biometric_ref"):
        queue_command(
            device,
            DeviceCommand.Kind.PUSH_USER,
            {"pin": user.biometric_ref, "name": user.login_name},
            actor=actor,
        )
        count += 1
    return count


def next_commands(device: AttendanceDevice, cfg: dict) -> list[str]:
    """Wire lines for this poll. A sent command waiting for its ack holds the queue until
    ``command_resend_seconds``; after ``command_max_attempts`` sends it expires."""
    driver = get_driver(device.profile.driver)
    now = timezone.now()
    resend = int(cfg.get("command_resend_seconds") or 120)
    max_attempts = int(cfg.get("command_max_attempts") or 3)
    per_poll = max(1, int(cfg.get("commands_per_poll") or 1))
    wires: list[str] = []
    with transaction.atomic():
        queue = (
            DeviceCommand.objects.select_for_update(skip_locked=True)
            .filter(device=device, status__in=[DeviceCommand.Status.QUEUED, DeviceCommand.Status.SENT])
            .order_by("id")
        )
        for cmd in queue[:50]:
            if len(wires) >= per_poll:
                break
            if cmd.status == DeviceCommand.Status.SENT:
                if cmd.sent_at and (now - cmd.sent_at).total_seconds() < resend:
                    break  # wait for the device to answer this one
                if cmd.attempts >= max_attempts:
                    cmd.status = DeviceCommand.Status.EXPIRED
                    cmd.done_at = now
                    cmd.save(update_fields=["status", "done_at"])
                    continue
            try:
                cmd.wire = driver.render_command(cmd.id, cmd.kind, cmd.payload, cfg)
            except ValueError as exc:
                logger.warning("biometric_command_unrenderable", extra={"command": cmd.id, "error": str(exc)})
                cmd.status = DeviceCommand.Status.FAILED
                cmd.done_at = now
                cmd.save(update_fields=["status", "done_at"])
                continue
            cmd.status = DeviceCommand.Status.SENT
            cmd.sent_at = now
            cmd.attempts += 1
            cmd.save(update_fields=["wire", "status", "sent_at", "attempts"])
            wires.append(cmd.wire)
    return wires


def apply_command_results(device: AttendanceDevice, results: list[tuple[int, int]]) -> int:
    now = timezone.now()
    done = 0
    for cmd_id, code in results:
        cmd = DeviceCommand.objects.filter(device=device, pk=cmd_id).first()  # scoped to this device
        if cmd is None or cmd.status in (DeviceCommand.Status.DONE, DeviceCommand.Status.FAILED):
            continue
        cmd.return_code = code
        cmd.done_at = now
        cmd.status = DeviceCommand.Status.DONE if code >= 0 else DeviceCommand.Status.FAILED
        cmd.save(update_fields=["return_code", "done_at", "status"])
        if cmd.status == DeviceCommand.Status.DONE and cmd.kind == DeviceCommand.Kind.PUSH_USER:
            pin = str(cmd.payload.get("pin") or "")
            if DEVICE_USER_ID_RE.match(pin):
                upsert_device_users(device, [(pin, str(cmd.payload.get("name") or "")[:64])])
        done += 1
    return done
