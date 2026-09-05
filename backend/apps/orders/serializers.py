from rest_framework import serializers
from django.core.exceptions import ObjectDoesNotExist

from apps.orders.models import Order, OrderItem, PortionSize
from apps.orders.services import drink_suggestions_for_order, follow_up_due


class OrderItemSerializer(serializers.ModelSerializer):
    menu_item_id = serializers.UUIDField(read_only=True, allow_null=True)

    class Meta:
        model = OrderItem
        fields = ("id", "menu_item_id", "name", "unit_price", "qty", "portion", "note", "created_at")
        read_only_fields = ("id", "created_at")


class OrderSerializer(serializers.ModelSerializer):
    items = OrderItemSerializer(many=True, read_only=True)
    table_id = serializers.UUIDField(source="table.id", read_only=True)
    table_name = serializers.CharField(source="table.name", read_only=True)
    staff_name = serializers.CharField(source="staff.name", read_only=True, allow_null=True)
    needs_follow_up = serializers.SerializerMethodField()
    drink_suggestions = serializers.SerializerMethodField()
    payment_amount = serializers.SerializerMethodField()
    payment_method = serializers.SerializerMethodField()
    paid_at = serializers.SerializerMethodField()
    discount_amount = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = (
            "id", "table_id", "table_name", "staff", "staff_name", "status", "note",
            "items", "placed_at", "served_at", "follow_up_at", "bill_printed_at", "closed_at",
            "needs_follow_up", "drink_suggestions",
            "payment_amount", "payment_method", "paid_at", "discount_amount",
            "created_at", "updated_at",
        )
        read_only_fields = (
            "id", "placed_at", "served_at", "follow_up_at", "bill_printed_at", "closed_at",
            "created_at", "updated_at",
        )

    def _payment(self, obj):
        try:
            return obj.payment
        except ObjectDoesNotExist:
            return None

    def get_payment_amount(self, obj):
        p = self._payment(obj)
        return p.amount if p else None

    def get_payment_method(self, obj):
        p = self._payment(obj)
        return p.method if p else None

    def get_paid_at(self, obj):
        p = self._payment(obj)
        if p and p.paid_at:
            return p.paid_at
        return obj.closed_at

    def get_discount_amount(self, obj):
        p = self._payment(obj)
        return p.discount_amount if p else None

    def get_needs_follow_up(self, obj) -> bool:
        return follow_up_due(obj)

    def get_drink_suggestions(self, obj):
        if obj.status != "SERVED" or obj.follow_up_at:
            return []
        return drink_suggestions_for_order(obj)

class OrderItemCreateSerializer(serializers.Serializer):
    menu_item_id = serializers.UUIDField(required=False, allow_null=True)
    menuItemId = serializers.UUIDField(required=False, allow_null=True)
    name = serializers.CharField()
    unit_price = serializers.IntegerField(required=False)
    unitPrice = serializers.IntegerField(required=False)
    qty = serializers.IntegerField(min_value=1, default=1)
    portion = serializers.ChoiceField(
        choices=PortionSize.choices,
        required=False,
        default=PortionSize.FULL,
    )
    note = serializers.CharField(required=False, allow_blank=True, allow_null=True)

    def validate(self, attrs):
        unit_price = attrs.get("unit_price") or attrs.get("unitPrice")
        if unit_price is None:
            raise serializers.ValidationError("unit_price is required")
        attrs["unit_price"] = unit_price
        menu_item_id = attrs.get("menu_item_id") or attrs.get("menuItemId")
        if menu_item_id:
            attrs["menu_item_id"] = menu_item_id
        attrs["portion"] = attrs.get("portion") or PortionSize.FULL
        if attrs.get("note") is None:
            attrs["note"] = ""
        return attrs


class OrderCreateSerializer(serializers.Serializer):
    table_id = serializers.UUIDField(required=False, allow_null=True)
    tableId = serializers.UUIDField(required=False, allow_null=True)
    note = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    items = OrderItemCreateSerializer(many=True)
    # Manager quick bill: skip kitchen ticket when closing immediately at counter
    bill_now = serializers.BooleanField(required=False, default=False)
    client_key = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=64,
        help_text="Idempotency key for offline retry (prevents duplicate KOTs).",
    )

    def validate(self, attrs):
        table_id = attrs.get("table_id") or attrs.get("tableId")
        attrs["table_id"] = table_id  # may be None → Counter
        if attrs.get("note") is None:
            attrs["note"] = ""
        if not attrs.get("items"):
            raise serializers.ValidationError({"items": "Add at least one item."})
        return attrs
