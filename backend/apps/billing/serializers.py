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
            "tax_amount",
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


class InvoiceCreateSerializer(serializers.Serializer):
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    currency_code = serializers.CharField(required=False, max_length=3)
    client_uuid = serializers.UUIDField(required=False, allow_null=True)


class InvoiceLineCreateSerializer(serializers.Serializer):
    menu_item_id = serializers.UUIDField()
    variant_id = serializers.UUIDField(required=False, allow_null=True)
    quantity = serializers.DecimalField(max_digits=12, decimal_places=3, default=1)
    tax_rate = serializers.DecimalField(
        max_digits=5, decimal_places=2, required=False, default="5.00"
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
