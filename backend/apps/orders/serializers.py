from __future__ import annotations

from decimal import Decimal

from rest_framework import serializers

from apps.orders.models import Order, OrderLine


class OrderLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderLine
        fields = (
            "id",
            "menu_item",
            "variant",
            "name_snapshot",
            "quantity",
            "unit_price",
            "status",
            "kitchen_note",
            "seat",
            "invoice",
            "void_reason",
            "created_at",
        )
        read_only_fields = fields


class OrderSerializer(serializers.ModelSerializer):
    lines = OrderLineSerializer(many=True, read_only=True)
    table_capacity = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = (
            "id",
            "number",
            "status",
            "table",
            "table_label",
            "table_capacity",
            "client_uuid",
            "notes",
            "invoice",
            "lines",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_table_capacity(self, obj: Order) -> int | None:
        table = getattr(obj, "table", None)
        if table is None:
            return None
        return int(table.capacity)


class OrderCreateSerializer(serializers.Serializer):
    table_id = serializers.UUIDField(required=False, allow_null=True)
    table_label = serializers.CharField(required=False, allow_blank=True, default="")
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    client_uuid = serializers.UUIDField(required=False, allow_null=True)


class OrderLineCreateSerializer(serializers.Serializer):
    menu_item_id = serializers.UUIDField()
    variant_id = serializers.UUIDField(required=False, allow_null=True)
    quantity = serializers.DecimalField(max_digits=12, decimal_places=3, default=1)
    kitchen_note = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=40
    )
    seat = serializers.CharField(required=False, allow_blank=True, default="")


class LineStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=OrderLine.Status.choices)


class LineSeatSerializer(serializers.Serializer):
    seat = serializers.CharField(required=False, allow_blank=True, default="")


class LineQuantitySerializer(serializers.Serializer):
    quantity = serializers.DecimalField(
        max_digits=12, decimal_places=3, min_value=Decimal("0.001")
    )
    # Required (≥3 chars) only when lowering a line already sent to the kitchen.
    reason = serializers.CharField(required=False, allow_blank=True, max_length=255)


class LineVoidSerializer(serializers.Serializer):
    reason = serializers.CharField(min_length=3, max_length=255)


class OrderCancelSerializer(serializers.Serializer):
    reason = serializers.CharField(min_length=3, max_length=255)


class BillOrderSerializer(serializers.Serializer):
    line_ids = serializers.ListField(
        child=serializers.UUIDField(), required=False, allow_empty=False
    )
    seat = serializers.CharField(required=False, allow_blank=True)
    client_uuid = serializers.UUIDField(required=False, allow_null=True)
