"""Expenses book: expense types, expense / salary vouchers, monthly salary amounts —
docs/v2/types/expenses.md."""
from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models.functions import Lower

from apps.core.models import TenantAwareModel


class ExpenseSettings(TenantAwareModel):
    """One row per shop. ``voucher_print`` is the superadmin switch (ops endpoint only)."""

    voucher_print = models.BooleanField(default=False)
    # The default types were created once; a hidden default is never re-seeded.
    types_seeded = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant"], name="expenses_settings_one_per_shop"),
        ]


class ExpenseType(TenantAwareModel):
    """The shop's own list (Chicken, Gas, …). Exactly one ``is_salary`` type per shop."""

    name = models.CharField(max_length=40)
    name_ml = models.CharField(max_length=40, blank=True, default="")
    is_salary = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "name"]
        constraints = [
            models.UniqueConstraint(
                "tenant", Lower("name"), name="expenses_type_tenant_name_ci_uniq"
            ),
            models.UniqueConstraint(
                fields=["tenant"],
                condition=models.Q(is_salary=True),
                name="expenses_one_salary_type_per_shop",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class Expense(TenantAwareModel):
    """Money paid out. Never deleted: a wrong entry is cancelled with a reason."""

    class Method(models.TextChoices):
        CASH = "cash", "Cash"
        UPI = "upi", "UPI"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        CANCELLED = "cancelled", "Cancelled"

    number = models.CharField(max_length=16)
    branch = models.ForeignKey("core.Branch", on_delete=models.PROTECT, related_name="expenses")
    expense_type = models.ForeignKey(ExpenseType, on_delete=models.PROTECT, related_name="expenses")
    # Snapshots: a renamed type keeps old vouchers as they were printed.
    type_name = models.CharField(max_length=40)
    type_name_ml = models.CharField(max_length=40, blank=True, default="")
    is_salary = models.BooleanField(default=False)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    currency_code = models.CharField(max_length=3, default="INR")
    method = models.CharField(max_length=8, choices=Method.choices)
    paid_to = models.CharField(max_length=80, blank=True, default="")
    note = models.CharField(max_length=200, blank=True, default="")
    staff = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="salary_expenses",
    )
    staff_name = models.CharField(max_length=64, blank=True, default="")
    salary_month = models.DateField(null=True, blank=True)  # first day of the month
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    # The branch's open till when a CASH entry was saved (Day close on). Cash expenses of a
    # session lower its expected cash (day-close.md § Expected cash).
    cash_session = models.ForeignKey(
        "cashdesk.CashSession",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="expenses",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.SET_NULL,
        related_name="expenses_created",
    )
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="expenses_cancelled",
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=200, blank=True, default="")
    client_uuid = models.UUIDField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="expenses_tenant_number_uniq"),
            models.UniqueConstraint(
                fields=["tenant", "client_uuid"],
                condition=models.Q(client_uuid__isnull=False),
                name="expenses_tenant_client_uuid_uniq",
            ),
            models.CheckConstraint(condition=models.Q(amount__gt=0), name="expenses_amount_positive"),
        ]
        indexes = [
            models.Index(fields=["tenant", "created_at"]),
            models.Index(fields=["tenant", "branch", "created_at"]),
            models.Index(fields=["tenant", "staff", "salary_month"]),
            models.Index(fields=["cash_session", "status"]),
        ]

    def __str__(self) -> str:
        return f"{self.number}:{self.type_name}:{self.amount}"


class StaffSalary(TenantAwareModel):
    """The monthly salary the owner set for one staff member (salary sheet)."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="salary_setting"
    )
    monthly_amount = models.DecimalField(max_digits=12, decimal_places=2)
    currency_code = models.CharField(max_length=3, default="INR")
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "user"], name="expenses_staff_salary_uniq"),
            models.CheckConstraint(
                condition=models.Q(monthly_amount__gte=0), name="expenses_salary_not_negative"
            ),
        ]
