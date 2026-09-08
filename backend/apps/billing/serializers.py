from __future__ import annotations

from rest_framework import serializers

from apps.billing.models import Invoice, InvoiceLine, Payment


class InvoiceLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = InvoiceLine
        fields = (
            "id",
            "menu_item",
            "variant",
            "name_snapshot",
            "quantity",
            "unit_price",
            "tax_rate",
            "line_subtotal",
            "line_tax",
            "line_total",
        )
        read_only_fields = fields


class PaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Payment
        fields = ("id", "method", "amount", "reference", "recorded_at")
        read_only_fields = fields


class InvoiceSerializer(serializers.ModelSerializer):
    lines = InvoiceLineSerializer(many=True, read_only=True)
    payments = PaymentSerializer(many=True, read_only=True)
    amount_paid = serializers.SerializerMethodField()
    amount_due = serializers.SerializerMethodField()
    tax_split_halves = serializers.SerializerMethodField()
    taxable_value = serializers.SerializerMethodField()
    gst_total = serializers.SerializerMethodField()
    gst_rate_percent = serializers.SerializerMethodField()
    cgst_rate_percent = serializers.SerializerMethodField()
    sgst_rate_percent = serializers.SerializerMethodField()
    cgst_amount = serializers.SerializerMethodField()
    sgst_amount = serializers.SerializerMethodField()

    class Meta:
        model = Invoice
        fields = (
            "id",
            "number",
            "status",
            "client_uuid",
            "currency_code",
            "subtotal",
            "discount_type",
            "discount_value",
            "discount_amount",
            "discount_reason",
            "service_charge_type",
            "service_charge_value",
            "service_charge_amount",
            "taxable_value",
            "tax_amount",
            "gst_total",
            "gst_rate_percent",
            "tax_split_halves",
            "cgst_rate_percent",
            "sgst_rate_percent",
            "cgst_amount",
            "sgst_amount",
            "total",
            "amount_paid",
            "amount_due",
            "notes",
            "closed_at",
            "lines",
            "payments",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_amount_paid(self, obj: Invoice) -> str:
        from apps.billing.services import invoice_amount_paid

        return str(invoice_amount_paid(obj))

    def get_amount_due(self, obj: Invoice) -> str:
        from apps.billing.services import invoice_amount_due

        return str(invoice_amount_due(obj))

    def _tax_disp(self, obj: Invoice) -> dict:
        from apps.core.tax_services import invoice_tax_display

        cache = getattr(self, "_tax_disp_cache", None)
        if cache is None:
            cache = {}
            setattr(self, "_tax_disp_cache", cache)
        key = str(obj.pk)
        if key not in cache:
            cache[key] = invoice_tax_display(tenant=obj.tenant, invoice=obj)
        return cache[key]

    def get_tax_split_halves(self, obj: Invoice) -> bool:
        return bool(self._tax_disp(obj)["tax_split_halves"])

    def get_taxable_value(self, obj: Invoice) -> str:
        return str(self._tax_disp(obj)["taxable_value"])

    def get_gst_total(self, obj: Invoice) -> str:
        return str(self._tax_disp(obj)["gst_total"])

    def get_gst_rate_percent(self, obj: Invoice) -> str:
        return str(self._tax_disp(obj)["gst_rate_percent"])

    def get_cgst_rate_percent(self, obj: Invoice) -> str | None:
        v = self._tax_disp(obj)["cgst_rate_percent"]
        return str(v) if v is not None else None

    def get_sgst_rate_percent(self, obj: Invoice) -> str | None:
        v = self._tax_disp(obj)["sgst_rate_percent"]
        return str(v) if v is not None else None

    def get_cgst_amount(self, obj: Invoice) -> str | None:
        v = self._tax_disp(obj)["cgst_amount"]
        return str(v) if v is not None else None

    def get_sgst_amount(self, obj: Invoice) -> str | None:
        v = self._tax_disp(obj)["sgst_amount"]
        return str(v) if v is not None else None


class InvoiceCreateSerializer(serializers.Serializer):
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    currency_code = serializers.CharField(required=False, max_length=3)
    client_uuid = serializers.UUIDField(required=False, allow_null=True)


class InvoiceLineCreateSerializer(serializers.Serializer):
    menu_item_id = serializers.UUIDField()
    variant_id = serializers.UUIDField(required=False, allow_null=True)
    quantity = serializers.DecimalField(max_digits=12, decimal_places=3, default=1)
    tax_rate = serializers.DecimalField(
        max_digits=5, decimal_places=2, required=False, allow_null=True
    )


class PaymentCreateSerializer(serializers.Serializer):
    method = serializers.ChoiceField(choices=Payment.Method.choices)
    amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    reference = serializers.CharField(required=False, allow_blank=True, default="")


class InvoicePricingSerializer(serializers.Serializer):
    discount_type = serializers.ChoiceField(
        choices=Invoice.ChargeType.choices, required=False
    )
    discount_value = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False
    )
    discount_reason = serializers.CharField(
        required=False, allow_blank=True, max_length=255
    )
    service_charge_type = serializers.ChoiceField(
        choices=Invoice.ChargeType.choices, required=False
    )
    service_charge_value = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False
    )
