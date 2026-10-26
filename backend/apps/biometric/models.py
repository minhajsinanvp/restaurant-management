"""Biometric attendance devices and punches — see docs/v2/types/biometric.md."""
from __future__ import annotations

import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from apps.core.models import TenantAwareModel, TenantManager


class DeviceProfile(models.Model):
    """Global (superadmin) protocol settings for one device family — the "global" layer."""

    class Driver(models.TextChoices):
        ZK_ADMS = "zk_adms", "eSSL / ZKTeco push (ADMS)"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.SlugField(max_length=64, unique=True)
    name = models.CharField(max_length=128)
    driver = models.CharField(max_length=32, choices=Driver.choices)
    # Merged over the driver's DEFAULTS; device.overrides go on top (apps.biometric.config).
    settings = models.JSONField(default=dict, blank=True)
    is_default = models.BooleanField(
        default=False, help_text="Profile given to new devices of this driver"
    )
    notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["driver", "code"]
        constraints = [
            models.UniqueConstraint(
                fields=["driver"],
                condition=models.Q(is_default=True),
                name="biometric_profile_one_default_per_driver",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.code} ({self.driver})"


class AttendanceSettings(models.Model):
    """Per-shop punch rules — the "shop" layer. Created on first read."""

    tenant = models.OneToOneField(
        "core.Tenant", on_delete=models.CASCADE, related_name="attendance_settings"
    )
    double_tap_seconds = models.PositiveIntegerField(
        default=120, validators=[MinValueValidator(10), MaxValueValidator(1800)]
    )
    max_shift_hours = models.PositiveIntegerField(
        default=16, validators=[MinValueValidator(4), MaxValueValidator(24)]
    )
    # Work hours for the attendance day view (biometric.md § Work hours, 2026-10-27). Shop-local
    # times; both or neither; end ≤ start = ends the next day. Never read by punch processing.
    work_start = models.TimeField(null=True, blank=True)
    work_end = models.TimeField(null=True, blank=True)
    # db_default keeps a DB-level DEFAULT 0, so code from before this column can still insert rows.
    late_grace_minutes = models.PositiveIntegerField(
        default=0, db_default=0, validators=[MinValueValidator(0), MaxValueValidator(120)]
    )
    half_day_minutes = models.PositiveIntegerField(
        null=True, blank=True, validators=[MinValueValidator(60), MaxValueValidator(720)]
    )
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"AttendanceSettings<{self.tenant_id}>"


class AttendanceDevice(models.Model):
    """One physical device. ``tenant`` null = pending (connected, not claimed by a shop)."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACTIVE = "active", "Active"
        DISABLED = "disabled", "Disabled"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        "core.Tenant",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="attendance_devices",
    )
    branch = models.ForeignKey(
        "core.Branch",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="attendance_devices",
    )
    profile = models.ForeignKey(DeviceProfile, on_delete=models.PROTECT, related_name="devices")
    # Globally unique (csap-erp lost this and routed punches to the wrong company).
    serial_number = models.CharField(max_length=40, unique=True)
    label = models.CharField(max_length=128, blank=True, default="")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    overrides = models.JSONField(default=dict, blank=True)
    claimed_at = models.DateTimeField(null=True, blank=True)
    # Punches older than this are stored as "history" and never touch shifts.
    apply_from = models.DateTimeField(null=True, blank=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    last_ip = models.GenericIPAddressField(null=True, blank=True)
    info = models.JSONField(default=dict, blank=True)
    att_stamp = models.CharField(max_length=32, blank=True, default="")
    op_stamp = models.CharField(max_length=32, blank=True, default="")
    last_punch_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = TenantManager()

    class Meta:
        ordering = ["serial_number"]
        indexes = [models.Index(fields=["tenant", "status"])]

    def __str__(self) -> str:
        return f"{self.serial_number} ({self.status})"


class DeviceUser(models.Model):
    """A user the device reported (ID + name only — never fingerprints)."""

    device = models.ForeignKey(AttendanceDevice, on_delete=models.CASCADE, related_name="device_users")
    device_user_id = models.CharField(max_length=32)
    name = models.CharField(max_length=64, blank=True, default="")
    last_seen_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["device_user_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["device", "device_user_id"], name="biometric_deviceuser_uniq"
            ),
        ]


class AttendanceEvent(TenantAwareModel):
    """One punch from a device."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPLIED = "applied", "Applied"
        UNLINKED = "unlinked", "No staff with this device ID"
        DUPLICATE = "duplicate", "Double tap"
        OUT_OF_ORDER = "out_of_order", "Older than the last punch"
        HISTORY = "history", "Before the device was added"
        REJECTED = "rejected", "Rejected"

    class Action(models.TextChoices):
        NONE = "", "—"
        IN = "in", "In"
        OUT = "out", "Out"

    device = models.ForeignKey(
        AttendanceDevice, null=True, blank=True, on_delete=models.SET_NULL, related_name="events"
    )
    device_serial = models.CharField(max_length=40)
    device_user_id = models.CharField(max_length=32)
    punch_at = models.DateTimeField()
    status_code = models.IntegerField(null=True, blank=True)
    verify_code = models.IntegerField(null=True, blank=True)
    work_code = models.CharField(max_length=16, blank=True, default="")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="attendance_events",
    )
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    action = models.CharField(max_length=4, choices=Action.choices, blank=True, default="")
    shift = models.ForeignKey(
        "core.StaffShift",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="attendance_events",
    )
    detail = models.CharField(max_length=255, blank=True, default="")
    raw = models.CharField(max_length=255, blank=True, default="")
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-punch_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["device_serial", "device_user_id", "punch_at"],
                name="biometric_event_device_user_time_uniq",
            ),
        ]
        indexes = [
            models.Index(fields=["tenant", "status", "punch_at"]),
            models.Index(fields=["tenant", "user", "punch_at"]),
            models.Index(fields=["tenant", "device_user_id"]),
        ]

    def __str__(self) -> str:
        return f"{self.device_serial}:{self.device_user_id}@{self.punch_at}"


class DeviceCommand(models.Model):
    """Queued device command. ``id`` is the wire id (``C:<id>:…``)."""

    class Kind(models.TextChoices):
        CHECK = "check", "Check"
        INFO = "info", "Info"
        REBOOT = "reboot", "Restart"
        QUERY_USERS = "query_users", "Read users"
        PUSH_USER = "push_user", "Send user"
        FETCH_LOGS = "fetch_logs", "Fetch punches"

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        SENT = "sent", "Sent"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"
        EXPIRED = "expired", "Expired"

    id = models.BigAutoField(primary_key=True)
    device = models.ForeignKey(AttendanceDevice, on_delete=models.CASCADE, related_name="commands")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    payload = models.JSONField(default=dict, blank=True)
    wire = models.TextField(blank=True, default="")
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.QUEUED)
    attempts = models.PositiveSmallIntegerField(default=0)
    sent_at = models.DateTimeField(null=True, blank=True)
    done_at = models.DateTimeField(null=True, blank=True)
    return_code = models.IntegerField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        indexes = [models.Index(fields=["device", "status", "id"])]

    def __str__(self) -> str:
        return f"C:{self.id}:{self.kind} ({self.status})"


class DeviceRequestLog(models.Model):
    """Raw device traffic for debugging firmware (7-day retention, template data redacted)."""

    device = models.ForeignKey(
        AttendanceDevice, null=True, blank=True, on_delete=models.SET_NULL, related_name="request_logs"
    )
    serial = models.CharField(max_length=64, blank=True, default="")
    method = models.CharField(max_length=8)
    path = models.CharField(max_length=128)
    query = models.CharField(max_length=512, blank=True, default="")
    body = models.TextField(blank=True, default="")
    response_status = models.PositiveSmallIntegerField()
    response_body = models.TextField(blank=True, default="")
    ip = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self) -> str:
        return f"{self.method} {self.path} {self.serial} → {self.response_status}"


class StaffBiometricConsent(TenantAwareModel):
    """The staff member agreed to use their fingerprint / face on the shop's devices (DPDP).

    One row per staff member; withdrawing sets ``withdrawn_at``, giving again reuses the row.
    Punch processing never reads this (staff linked before 2026-10-27 have no row) —
    biometric.md § Staff consent.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="biometric_consent"
    )
    given_at = models.DateTimeField()
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    withdrawn_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-given_at"]

    def __str__(self) -> str:
        state = "withdrawn" if self.withdrawn_at else "active"
        return f"consent<{self.user_id}> {state}"

    @property
    def is_active(self) -> bool:
        return self.withdrawn_at is None


class StaffWorkHours(TenantAwareModel):
    """A staff member's own shift times (else the shop's ``AttendanceSettings`` times apply).

    Shop-local; ``work_end`` before ``work_start`` = ends the next day — biometric.md § Work hours.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="work_hours"
    )
    work_start = models.TimeField()
    work_end = models.TimeField()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(work_start=models.F("work_end")),
                name="biometric_staffworkhours_start_ne_end",
            ),
        ]

    def __str__(self) -> str:
        return f"hours<{self.user_id}> {self.work_start:%H:%M}-{self.work_end:%H:%M}"
