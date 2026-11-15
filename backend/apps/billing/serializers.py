from __future__ import annotations

from decimal import Decimal

from rest_framework import serializers

from apps.billing.models import Invoice, InvoiceLine, Payment
from apps.core.serializers import StaffRefSerializer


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
            "hsn_sac_code",
            "taxable_value",
            "cgst_rate",
            "sgst_rate",
            "igst_rate",
            "cgst_amount",
            "sgst_amount",
            "igst_amount",
            "modifiers",
            # Item adjustment copied from the order line (line-discounts.md)
            "discount_type",
            "discount_value",
            "discount_reason",
            "discount_amount",
            # Packing charge (packing-charge.md)
            "packing_unit_charge",
            "packing_amount",
            "order_line",
        )
        read_only_fields = fields


class PaymentSerializer(serializers.ModelSerializer):
    # staff-sales.md: who took the money (StaffRef | null).
    received_by = StaffRefSerializer(read_only=True, allow_null=True)

    class Meta:
        model = Payment
        fields = ("id", "method", "amount", "reference", "recorded_at", "received_by")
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
    igst_amount = serializers.SerializerMethodField()
    service_charge_applied = serializers.SerializerMethodField()
    service_charge_label = serializers.SerializerMethodField()
    is_no_charge = serializers.SerializerMethodField()
    # staff-sales.md: whose sale (StaffRef | null); selectors select_related it.
    taken_by = StaffRefSerializer(read_only=True, allow_null=True)

    class Meta:
        model = Invoice
        fields = (
            "id",
            "number",
            "status",
            "client_uuid",
            "currency_code",
            "subtotal",
            "line_discount_amount",
            "no_charge_amount",
            "is_no_charge",
            "discount_type",
            "discount_value",
            "discount_amount",
            "discount_reason",
            "service_charge_type",
            "service_charge_value",
            "service_charge_amount",
            "packing_applied",  # packing-charge.md
            "packing_charge_amount",
            "prices_include_tax",  # tax-profile.md: GST is inside the prices
            "taxable_value",
            "tax_amount",
            "gst_total",
            "gst_rate_percent",
            "tax_split_halves",
            "cgst_rate_percent",
            "sgst_rate_percent",
            "cgst_amount",
            "sgst_amount",
            "igst_amount",
            "service_charge_applied",
            "service_charge_label",
            "round_off",
            "document_type",
            "buyer_name",
            "buyer_gstin",
            "buyer_address",
            "buyer_phone",
            "place_of_supply_state",
            "reprint_count",
            "pre_bill_printed_at",  # quick-bill.md § Printing when a bill is paid
            "pay_later",  # quick-bill.md § Leaving an open bill
            "total",
            "amount_paid",
            "amount_due",
            "notes",
            "closed_at",
            "taken_by",  # staff-sales.md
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

    def get_igst_amount(self, obj: Invoice) -> str:
        return str(self._tax_disp(obj)["igst_amount"])

    def get_service_charge_applied(self, obj: Invoice) -> bool:
        return obj.service_charge_type != Invoice.ChargeType.NONE and bool(
            obj.service_charge_amount
        )

    def get_service_charge_label(self, obj: Invoice) -> str:
        from apps.billing.receipt import SERVICE_CHARGE_LABEL

        return SERVICE_CHARGE_LABEL

    def get_is_no_charge(self, obj: Invoice) -> bool:
        from apps.billing.selectors import invoice_is_no_charge

        return invoice_is_no_charge(obj)


class UnpaidBillSerializer(serializers.ModelSerializer):
    """``UnpaidBill`` (quick-bill.md): an open bill on the counter's Unpaid bills strip. Load
    with ``selectors.list_unpaid_invoices`` (sets ``unpaid_order``, prefetches payments)."""

    order_id = serializers.SerializerMethodField()
    order_number = serializers.SerializerMethodField()
    label = serializers.SerializerMethodField()
    token_number = serializers.SerializerMethodField()
    # takeaway-tokens.md § Parcel contact: from the bill's order ("" when none).
    parcel_name = serializers.SerializerMethodField()
    parcel_phone = serializers.SerializerMethodField()
    amount_paid = serializers.SerializerMethodField()
    amount_due = serializers.SerializerMethodField()
    taken_by = StaffRefSerializer(read_only=True, allow_null=True)

    class Meta:
        model = Invoice
        fields = (
            "id",
            "number",
            "order_id",
            "order_number",
            "label",
            "token_number",
            "parcel_name",
            "parcel_phone",
            "total",
            "amount_paid",
            "amount_due",
            "currency_code",
            "created_at",
            "taken_by",
            "pre_bill_printed_at",  # quick-bill.md § Printing when a bill is paid
        )
        read_only_fields = fields

    @staticmethod
    def _order(obj: Invoice):
        return getattr(obj, "unpaid_order", None)

    def get_order_id(self, obj: Invoice) -> str | None:
        order = self._order(obj)
        return str(order.id) if order is not None else None

    def get_order_number(self, obj: Invoice) -> str:
        order = self._order(obj)
        return order.number if order is not None else ""

    def get_label(self, obj: Invoice) -> str:
        order = self._order(obj)
        return order.table_label if order is not None else ""

    def get_token_number(self, obj: Invoice) -> int | None:
        # Same rule as the receipt: shown while the order is takeaway (takeaway-tokens.md).
        order = self._order(obj)
        return order.token_number if order is not None and order.shows_token else None

    def get_parcel_name(self, obj: Invoice) -> str:
        order = self._order(obj)
        return order.parcel_name if order is not None else ""

    def get_parcel_phone(self, obj: Invoice) -> str:
        order = self._order(obj)
        return order.parcel_phone if order is not None else ""

    def get_amount_paid(self, obj: Invoice) -> str:
        from apps.billing.services import invoice_amount_paid

        return str(invoice_amount_paid(obj))

    def get_amount_due(self, obj: Invoice) -> str:
        from apps.billing.services import invoice_amount_due

        return str(invoice_amount_due(obj))


SPLIT_PAY_MIN_PARTS = 2
SPLIT_PAY_MAX_PARTS = 3


class SplitPaymentPartSerializer(serializers.Serializer):
    """One part of a split pay (quick-bill.md § Discount and split pay). ``amount`` is left out
    on the last part only: it takes the rest."""

    method = serializers.ChoiceField(
        choices=Payment.Method.choices,
        error_messages={"invalid_choice": "Pay by cash, upi or card."},
    )
    amount = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False, allow_null=True,
        min_value=Decimal("0.01"),
        error_messages={"min_value": "Each part must be more than 0."},
    )
    reference = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=64,
        error_messages={"max_length": "Payment reference can be at most 64 characters."},
    )


def validate_split_parts(parts: list[dict]) -> list[dict]:
    """2–3 parts, each method once, an amount on every part but the last (which has none)."""
    if not SPLIT_PAY_MIN_PARTS <= len(parts) <= SPLIT_PAY_MAX_PARTS:
        raise serializers.ValidationError(
            f"Split pay takes {SPLIT_PAY_MIN_PARTS} or {SPLIT_PAY_MAX_PARTS} parts."
        )
    methods = [p["method"] for p in parts]
    if len(set(methods)) != len(methods):
        raise serializers.ValidationError("Use each payment method once.")
    for part in parts[:-1]:
        if part.get("amount") is None:
            raise serializers.ValidationError("Send an amount for every part but the last.")
    if parts[-1].get("amount") is not None:
        raise serializers.ValidationError("Leave the amount out of the last part: it takes the rest.")
    return parts


class InvoiceSettleSerializer(serializers.Serializer):
    """``POST /billing/invoices/<id>/settle/`` (quick-bill.md): pay what is due + close, with
    one ``method`` or split ``payments`` (§ Discount and split pay)."""

    method = serializers.ChoiceField(
        choices=Payment.Method.choices,
        required=False,
        error_messages={"invalid_choice": "Pay by cash, upi or card."},
    )
    reference = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=64,
        error_messages={"max_length": "Payment reference can be at most 64 characters."},
    )
    payments = SplitPaymentPartSerializer(many=True, required=False)
    expected_due = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False, allow_null=True
    )

    def validate_payments(self, value):
        return validate_split_parts(value)

    def validate(self, attrs):
        has_method = bool(attrs.get("method"))
        has_parts = bool(attrs.get("payments"))
        if has_method == has_parts:
            raise serializers.ValidationError(
                {"method": ["Pick how the customer pays: one method or split payments."]}
            )
        return attrs


class InvoiceNoChargeSerializer(serializers.Serializer):
    """``POST /billing/invoices/<id>/no-charge/`` — reason rules in ``set_invoice_no_charge``."""

    reason = serializers.CharField(required=False, allow_blank=True, allow_null=True, max_length=1000)


class InvoiceCreateSerializer(serializers.Serializer):
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    currency_code = serializers.CharField(required=False, max_length=3)
    client_uuid = serializers.UUIDField(required=False, allow_null=True)


class InvoiceLineCreateSerializer(serializers.Serializer):
    menu_item_id = serializers.UUIDField()
    variant_id = serializers.UUIDField(required=False, allow_null=True)
    # qty > 0 (BIL 3): a 0 or minus line used to be accepted and lowered the bill.
    quantity = serializers.DecimalField(
        max_digits=12,
        decimal_places=3,
        default=1,
        min_value=Decimal("0.001"),
        max_value=Decimal("999"),
        error_messages={
            "min_value": "Quantity must be more than 0.",
            "max_value": "Quantity can be at most 999.",
        },
    )
    tax_rate = serializers.DecimalField(
        max_digits=5, decimal_places=2, required=False, allow_null=True
    )


class PaymentCreateSerializer(serializers.Serializer):
    method = serializers.ChoiceField(choices=Payment.Method.choices)
    amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    reference = serializers.CharField(required=False, allow_blank=True, default="")
    # Client key per payment attempt (also accepted as the Idempotency-Key header).
    idempotency_key = serializers.CharField(
        required=False, allow_blank=True, max_length=64, default=""
    )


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


class InvoiceBuyerSerializer(serializers.Serializer):
    """B2B buyer details — all optional; blank clears. See billing.md § Buyer details."""

    buyer_name = serializers.CharField(required=False, allow_blank=True, max_length=255)
    buyer_gstin = serializers.CharField(required=False, allow_blank=True, max_length=20)
    buyer_address = serializers.CharField(required=False, allow_blank=True, max_length=512)
    buyer_phone = serializers.CharField(required=False, allow_blank=True, max_length=32)
    place_of_supply_state = serializers.CharField(
        required=False, allow_blank=True, max_length=2
    )
