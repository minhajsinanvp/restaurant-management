import uuid

from django.db import models

from apps.orders.models import Order
from apps.tenants.models import Tenant


class PaymentMethod(models.TextChoices):
    CASH = "CASH", "Cash"
    UPI = "UPI", "UPI"
    CARD = "CARD", "Card"
    OTHER = "OTHER", "Other"


class RestaurantSettings(models.Model):
    tenant = models.OneToOneField(Tenant, on_delete=models.CASCADE, related_name="settings")
    restaurant_name = models.CharField(max_length=128, default="Restaurant")
    phone = models.CharField(max_length=32, blank=True, null=True)
    gstin = models.CharField(max_length=32, blank=True, null=True)
    currency = models.CharField(max_length=8, default="INR")
    tax_percent = models.FloatField(default=5.0)
    address_line = models.CharField(max_length=255, blank=True, default="")

    def __str__(self):
        return f"Settings for {self.tenant.name}"


class Payment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.OneToOneField(Order, on_delete=models.CASCADE, related_name="payment")
    method = models.CharField(max_length=16, choices=PaymentMethod.choices, default=PaymentMethod.CASH)
    amount = models.IntegerField()
    paid_at = models.DateTimeField(auto_now_add=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Payment {self.amount} for {self.order_id}"
