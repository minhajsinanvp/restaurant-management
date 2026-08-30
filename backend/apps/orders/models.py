import uuid

from django.db import models

from apps.accounts.models import User
from apps.catalog.models import MenuItem
from apps.floor.models import DiningTable
from apps.tenants.models import TenantOwnedModel


class OrderStatus(models.TextChoices):
    OPEN = "OPEN", "Open"
    SENT = "SENT", "Sent"
    READY = "READY", "Ready"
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
    closed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-placed_at"]

    def __str__(self):
        return f"Order {self.id} ({self.status})"


class OrderItem(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    menu_item = models.ForeignKey(MenuItem, on_delete=models.SET_NULL, null=True, blank=True)
    name = models.CharField(max_length=128)
    unit_price = models.IntegerField()
    qty = models.IntegerField(default=1)
    note = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.qty}x {self.name}"
