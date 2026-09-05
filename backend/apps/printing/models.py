import uuid

from django.db import models
from django.utils import timezone

from apps.common.models import SoftDeleteModel
from apps.orders.models import Order
from apps.tenants.models import TenantOwnedModel


class KitchenStation(TenantOwnedModel):
    """Logical kitchen area (tandoor, bar, mains) that routes to a printer."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=128)
    sort_order = models.IntegerField(default=0)
    printer = models.ForeignKey(
        "printing.Printer",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="stations",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["sort_order", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"],
                name="uniq_kitchen_station_per_tenant",
            ),
        ]

    def __str__(self):
        return self.name


class PrinterPurpose(models.TextChoices):
    KITCHEN = "KITCHEN", "Kitchen (KOT)"
    CASHIER = "CASHIER", "Cashier (bills)"
    ANY = "ANY", "Any / unassigned"


class Printer(TenantOwnedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=128)
    host = models.CharField(max_length=128, blank=True, null=True)
    port = models.IntegerField(default=9100)
    connection = models.CharField(
        max_length=16,
        default="LAN",
        help_text="LAN | WIFI | USB | BT — informational; agent uses host/port.",
    )
    purpose = models.CharField(
        max_length=16,
        choices=PrinterPurpose.choices,
        default=PrinterPurpose.ANY,
        db_index=True,
        help_text="CASHIER = bill agent on PC; KITCHEN = mobile KOT print.",
    )
    last_seen_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name

    def mark_seen(self, error: str = ""):
        self.last_seen_at = timezone.now()
        self.last_error = (error or "")[:255]
        self.save(update_fields=["last_seen_at", "last_error", "updated_at"])


class PrintJobKind(models.TextChoices):
    KOT = "KOT", "Kitchen ticket"
    BILL = "BILL", "Customer bill"


class PrintJobStatus(models.TextChoices):
    QUEUED = "QUEUED", "Queued"
    PRINTING = "PRINTING", "Printing"
    DONE = "DONE", "Done"
    FAILED = "FAILED", "Failed"


class PrintJob(SoftDeleteModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="print_jobs")
    printer = models.ForeignKey(
        Printer, on_delete=models.SET_NULL, null=True, blank=True, related_name="jobs"
    )
    station = models.ForeignKey(
        KitchenStation,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="jobs",
    )
    kind = models.CharField(
        max_length=8,
        choices=PrintJobKind.choices,
        default=PrintJobKind.KOT,
        db_index=True,
    )
    payload = models.TextField()
    status = models.CharField(
        max_length=32,
        choices=PrintJobStatus.choices,
        default=PrintJobStatus.QUEUED,
        db_index=True,
    )
    attempts = models.PositiveIntegerField(default=0)
    last_error = models.CharField(max_length=255, blank=True, default="")
    client_key = models.CharField(
        max_length=191,
        blank=True,
        default="",
        db_index=True,
        help_text="Idempotency key to avoid duplicate KOTs on offline retry.",
    )
    printed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"PrintJob {self.id} ({self.status})"
