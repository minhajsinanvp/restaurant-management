from __future__ import annotations

from rest_framework import serializers

from apps.fiscal.models import CreditNote, CreditNoteLine


class CreditNoteLineInputSerializer(serializers.Serializer):
    invoice_line_id = serializers.UUIDField()
    quantity = serializers.DecimalField(max_digits=12, decimal_places=3)


class CreditNoteCreateSerializer(serializers.Serializer):
    mode = serializers.ChoiceField(choices=CreditNote.Mode.choices)
    lines = CreditNoteLineInputSerializer(many=True, required=False)
    amount = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False, allow_null=True
    )
    reason_code = serializers.ChoiceField(choices=CreditNote.Reason.choices)
    reason_note = serializers.CharField(
        required=False, allow_blank=True, max_length=255, default=""
    )
    refund_method = serializers.ChoiceField(choices=CreditNote.RefundMethod.choices)
    restock = serializers.BooleanField(required=False, default=False)
    idempotency_key = serializers.CharField(
        required=False, allow_blank=True, max_length=64, default=""
    )


class CreditNoteLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = CreditNoteLine
        fields = (
            "id",
            "invoice_line",
            "name_snapshot",
            "hsn_sac_code",
            "quantity",
            "unit_price",
            "taxable_value",
            "cgst_rate",
            "sgst_rate",
            "igst_rate",
            "cgst_amount",
            "sgst_amount",
            "igst_amount",
            "line_total",
            "modifiers",
        )
        read_only_fields = fields


class CreditNoteSerializer(serializers.ModelSerializer):
    lines = CreditNoteLineSerializer(many=True, read_only=True)
    created_by_name = serializers.SerializerMethodField()
    approved_by_name = serializers.SerializerMethodField()

    class Meta:
        model = CreditNote
        fields = (
            "id",
            "number",
            "invoice",
            "branch",
            "original_invoice_number",
            "original_invoice_date",
            "series",
            "financial_year",
            "mode",
            "reason_code",
            "reason_note",
            "refund_method",
            "restock",
            "currency_code",
            "taxable_total",
            "cgst_total",
            "sgst_total",
            "igst_total",
            "tax_total",
            "round_off",
            "total",
            "issued_at",
            "reprint_count",
            "created_by",
            "created_by_name",
            "approved_by",
            "approved_by_name",
            "lines",
        )
        read_only_fields = fields

    @staticmethod
    def _name(user) -> str:
        if user is None:
            return ""
        return user.login_name or user.email or ""

    def get_created_by_name(self, obj: CreditNote) -> str:
        return self._name(obj.created_by)

    def get_approved_by_name(self, obj: CreditNote) -> str:
        return self._name(obj.approved_by)
