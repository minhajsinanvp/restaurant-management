from django.contrib import admin

from apps.billing.models import Invoice, InvoiceLine, Payment


class InvoiceLineInline(admin.TabularInline):
    model = InvoiceLine
    extra = 0
    readonly_fields = (
        "name_snapshot",
        "quantity",
        "unit_price",
        "tax_rate",
        "line_subtotal",
        "line_tax",
        "line_total",
    )


class PaymentInline(admin.TabularInline):
    model = Payment
    extra = 0
    raw_id_fields = ("received_by",)  # no all-shops user dropdown


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ("number", "status", "total", "currency_code", "tenant", "closed_at")
    list_filter = ("status",)
    search_fields = ("number",)
    raw_id_fields = ("taken_by",)
    inlines = [InvoiceLineInline, PaymentInline]


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("invoice", "method", "amount", "reference", "recorded_at", "tenant")
    list_filter = ("method",)
    raw_id_fields = ("received_by",)
