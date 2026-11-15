"""Payroll: pay rates, bonus / cut per month, locked months — docs/v2/types/payroll.md.

Salary payments are not stored here: they are Expenses-book salary entries
(``expenses.Expense`` with ``is_salary=True``, ``staff``, ``salary_month``).
"""
from __future__ import annotations

from django.conf import settings
from django.db import models

from apps.core.models import TenantAwareModel


class PayRate(TenantAwareModel):
    """Pay history: the rate on a day = the latest ``effective_from <= day``."""

    class PayType(models.TextChoices):
        MONTHLY = "monthly", "Monthly"
        DAILY = "daily", "Daily"
        HOURLY = "hourly", "Hourly"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="pay_rates")
    pay_type = models.CharField(max_length=8, choices=PayType.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=2)  # per month / day / hour
    currency_code = models.CharField(max_length=3, default="INR")
    effective_from = models.DateField()
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["user_id", "effective_from"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "user", "effective_from"], name="payroll_rate_one_per_day"
            ),
            models.CheckConstraint(condition=models.Q(amount__gte=0), name="payroll_rate_not_negative"),
        ]

    def __str__(self) -> str:
        return f"{self.user_id}:{self.pay_type}:{self.amount}@{self.effective_from}"


class PayAdjustment(TenantAwareModel):
    """A bonus or a cut for one staff member and one month."""

    class Kind(models.TextChoices):
        BONUS = "bonus", "Bonus"
        DEDUCTION = "deduction", "Cut"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="pay_adjustments"
    )
    month = models.DateField()  # first day of the month
    kind = models.CharField(max_length=10, choices=Kind.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    note = models.CharField(max_length=120)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["created_at"]
        indexes = [models.Index(fields=["tenant", "month"])]
        constraints = [
            models.CheckConstraint(condition=models.Q(amount__gt=0), name="payroll_adjustment_positive"),
        ]


class PayrollMonth(TenantAwareModel):
    """A locked month: ``snapshot`` keeps each row's earned / basis / bonus / deductions."""

    month = models.DateField()  # first day of the month
    locked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    locked_at = models.DateTimeField()
    snapshot = models.JSONField(default=dict)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "month"], name="payroll_month_one_per_shop"),
        ]
