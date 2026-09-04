import uuid

from django.db import models

from apps.common.models import SoftDeleteModel
from apps.orders.models import Order
from apps.tenants.models import Tenant


class PaymentMethod(models.TextChoices):
    CASH = "CASH", "Cash"
    UPI = "UPI", "UPI"
    CARD = "CARD", "Card"
    OTHER = "OTHER", "Other"


class RestaurantSettings(SoftDeleteModel):
    tenant = models.OneToOneField(Tenant, on_delete=models.CASCADE, related_name="settings")
    restaurant_name = models.CharField(max_length=128, default="Restaurant")
    phone = models.CharField(max_length=32, blank=True, null=True)
    gstin = models.CharField(max_length=32, blank=True, null=True)
    currency = models.CharField(max_length=8, default="INR")
    tax_percent = models.FloatField(default=5.0)
    tax_inclusive = models.BooleanField(
        default=False,
        help_text="If true, menu prices already include tax. If false, tax is added on top.",
    )
    cgst_percent = models.FloatField(
        default=2.5,
        help_text="Central GST % (usually half of total GST).",
    )
    sgst_percent = models.FloatField(
        default=2.5,
        help_text="State GST % (usually half of total GST).",
    )
    cgst_label = models.CharField(max_length=32, default="CGST")
    sgst_label = models.CharField(max_length=32, default="SGST")
    kitchen_alert_minutes = models.PositiveIntegerField(
        default=15,
        help_text="Minutes in kitchen before ticket turns red and shakes on staff boards.",
    )
    address_line = models.CharField(max_length=255, blank=True, default="")

    def __str__(self):
        return f"Settings for {self.tenant.name}"


class Payment(SoftDeleteModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.OneToOneField(Order, on_delete=models.CASCADE, related_name="payment")
    method = models.CharField(max_length=16, choices=PaymentMethod.choices, default=PaymentMethod.CASH)
    amount = models.IntegerField()
    amount_tendered = models.IntegerField(
        null=True,
        blank=True,
        help_text="Cash given by guest (table total). Optional.",
    )
    change_due = models.IntegerField(
        null=True,
        blank=True,
        help_text="Change returned (tendered − bill). Optional.",
    )
    discount_amount = models.IntegerField(
        null=True,
        blank=True,
        help_text="Table-level discount in ₹ applied at close (before tax).",
    )
    paid_at = models.DateTimeField(auto_now_add=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Payment {self.amount} for {self.order_id}"
