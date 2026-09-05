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

    # --- P0 ops controls (shop + superadmin editable) ---
    idle_lock_minutes = models.PositiveIntegerField(
        default=10,
        help_text="Auto-lock staff devices after this many idle minutes (PIN unlock).",
    )
    discount_pin_percent = models.FloatField(
        default=10.0,
        help_text="Discount ≥ this % of subtotal requires manager PIN.",
    )
    void_require_pin_after_kot = models.BooleanField(
        default=True,
        help_text="Require manager PIN to void/remove items after KOT printed.",
    )
    close_guard_unserved = models.BooleanField(
        default=True,
        help_text="Block (or warn) bill close while kitchen items unserved.",
    )
    invoice_prefix = models.CharField(max_length=16, blank=True, default="")
    fy_start_month = models.PositiveSmallIntegerField(
        default=4,
        help_text="Financial year start month (India default April=4).",
    )
    cash_rounding = models.CharField(
        max_length=16,
        default="nearest_1",
        help_text="none | nearest_0_5 | nearest_1",
    )
    paper_width_mm = models.PositiveSmallIntegerField(
        default=80,
        help_text="Thermal paper width: 58 or 80.",
    )
    printer_heartbeat_seconds = models.PositiveIntegerField(
        default=30,
        help_text="Printer marked offline if no heartbeat within this window.",
    )
    kot_printer = models.ForeignKey(
        "printing.Printer",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Default printer for staff order KOTs (when no station printer).",
    )
    bill_printer = models.ForeignKey(
        "printing.Printer",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Printer for cashier / customer bills.",
    )
    staff_bill_printer = models.ForeignKey(
        "printing.Printer",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Printer for floor staff bill prints. Falls back to bill_printer when empty.",
    )
    print_fallback_enabled = models.BooleanField(
        default=True,
        help_text="If primary printer offline/inactive, try another active printer.",
    )
    print_fallback_to_cashier = models.BooleanField(
        default=True,
        help_text="Allow KOT to fall back to bill/cashier printer when kitchen printer fails.",
    )
    staff_can_print_bill = models.BooleanField(
        default=False,
        help_text="Allow floor staff to print customer bill to the bill printer.",
    )
    training_mode = models.BooleanField(
        default=False,
        help_text="Sandbox: no live KOT / invoice / sales when enabled.",
    )
    manager_pin_hash = models.CharField(
        max_length=128,
        blank=True,
        null=True,
        help_text="4-digit manager override PIN (voids, high discounts).",
    )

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
