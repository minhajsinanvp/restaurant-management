"""Cash desk: till sessions, petty cash, X/Z reports — docs/v2/types/day-close.md."""
from __future__ import annotations

from django.conf import settings
from django.db import models

from apps.core.models import TenantAwareModel


class CashSession(TenantAwareModel):
    """One till session per branch: opening float → sales → blind count → Z report."""

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        CLOSED = "closed", "Closed"

    branch = models.ForeignKey(
        "core.Branch", on_delete=models.PROTECT, related_name="cash_sessions"
    )
    terminal_label = models.CharField(max_length=64, blank=True, default="")
    business_date = models.DateField()
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.OPEN)
    currency_code = models.CharField(max_length=3, default="INR")

    opened_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.SET_NULL,
        related_name="cash_sessions_opened",
    )
    opened_at = models.DateTimeField()
    opening_float = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="cash_sessions_closed",
    )
    closed_at = models.DateTimeField(null=True, blank=True)
    counted_cash = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    denominations = models.JSONField(default=dict, blank=True)  # {"500": 4, "100": 7, ...}
    expected_cash = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    variance = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    variance_approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="cash_variances_approved",
    )
    force_closed = models.BooleanField(default=False)
    force_close_reason = models.CharField(max_length=255, blank=True, default="")
    notes = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["-opened_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "branch"],
                condition=models.Q(status="open"),
                name="cashdesk_one_open_session_per_branch",
            ),
        ]
        indexes = [models.Index(fields=["tenant", "branch", "-business_date"])]

    def __str__(self) -> str:
        return f"{self.branch_id}:{self.business_date}:{self.status}"


class CashMovement(TenantAwareModel):
    """Petty cash pay-in / pay-out during a session."""

    class Kind(models.TextChoices):
        PAY_IN = "pay_in", "Pay in"
        PAY_OUT = "pay_out", "Pay out"

    session = models.ForeignKey(CashSession, on_delete=models.PROTECT, related_name="movements")
    kind = models.CharField(max_length=8, choices=Kind.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    reason = models.CharField(max_length=255)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.SET_NULL,
        related_name="cash_movements",
    )

    class Meta:
        ordering = ["created_at"]


class ZReport(TenantAwareModel):
    """Final day report. Immutable JSON snapshot so every reprint is identical."""

    session = models.OneToOneField(CashSession, on_delete=models.PROTECT, related_name="z_report")
    branch = models.ForeignKey("core.Branch", on_delete=models.PROTECT, related_name="z_reports")
    number = models.PositiveIntegerField()
    business_date = models.DateField()
    snapshot = models.JSONField()
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.SET_NULL,
        related_name="z_reports",
    )

    class Meta:
        ordering = ["-number"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "branch", "number"], name="cashdesk_zreport_branch_number_uniq"
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Z report is immutable")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Z report is immutable")

    def __str__(self) -> str:
        return f"Z{self.number}:{self.business_date}"
