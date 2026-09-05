import uuid

from django.db import models

from apps.accounts.models import User
from apps.catalog.models import MenuItem
from apps.common.models import SoftDeleteModel
from apps.floor.models import DiningTable
from apps.tenants.models import TenantOwnedModel


class OrderStatus(models.TextChoices):
    OPEN = "OPEN", "Open"
    SENT = "SENT", "Sent"
    READY = "READY", "Ready"  # legacy — treat like waiting for pickup
    TAKEN = "TAKEN", "Taken"  # server picked up from pass
    SERVED = "SERVED", "Served"
    PAID = "PAID", "Paid"
    CANCELLED = "CANCELLED", "Cancelled"


class Order(TenantOwnedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    table = models.ForeignKey(DiningTable, on_delete=models.CASCADE, related_name="orders")
    staff = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="orders")
    status = models.CharField(max_length=16, choices=OrderStatus.choices, default=OrderStatus.OPEN)
    note = models.TextField(blank=True, null=True)
    placed_at = models.DateTimeField(auto_now_add=True)
    served_at = models.DateTimeField(null=True, blank=True)
    follow_up_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When staff completed the post-serve guest check",
    )
    bill_printed_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When a guest bill was printed (staff or cashier) for this order.",
    )
    closed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-placed_at"]

    def delete(self, using=None, keep_parents=False):
        # Soft-delete line items + print jobs with the ticket
        from apps.printing.models import PrintJob

        OrderItem.all_objects.filter(order_id=self.pk).update(is_active=False)
        PrintJob.all_objects.filter(order_id=self.pk).update(is_active=False)
        try:
            from apps.billing.models import Payment

            Payment.all_objects.filter(order_id=self.pk).update(is_active=False)
        except Exception:
            pass
        super().delete(using=using, keep_parents=keep_parents)

    def __str__(self):
        return f"Order {self.id} ({self.status})"


class PortionSize(models.TextChoices):
    FULL = "FULL", "Full"
    HALF = "HALF", "Half"
    THREE_QUARTER = "THREE_QUARTER", "Three-quarter"
    QUARTER = "QUARTER", "Quarter"


class OrderItem(SoftDeleteModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    menu_item = models.ForeignKey(MenuItem, on_delete=models.SET_NULL, null=True, blank=True)
    name = models.CharField(max_length=128)
    unit_price = models.IntegerField()
    qty = models.IntegerField(default=1)
    portion = models.CharField(
        max_length=16,
        choices=PortionSize.choices,
        default=PortionSize.FULL,
    )
    note = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.qty}x {self.name}"
