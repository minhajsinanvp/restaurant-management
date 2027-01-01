from __future__ import annotations

from decimal import Decimal

from rest_framework import serializers

from apps.billing.serializers import SplitPaymentPartSerializer, validate_split_parts
from apps.core.serializers import StaffRefSerializer
from apps.orders.contact import ParcelContactFields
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
            "modifiers",
            # Item adjustment (line-discounts.md)
            "discount_type",
            "discount_value",
            "discount_reason",
            "discount_amount",
            "created_at",
            # Service speed (service-speed.md § 1): went to the kitchen / first ready.
            "sent_at",
            "ready_at",
        )
        read_only_fields = fields


class KdsOrderLineSerializer(OrderLineSerializer):
    """KDS line: ``modifiers`` is the list of option names in snapshot order (modifiers.md
    § Kitchen) instead of the full snapshot objects; ``normal_minutes`` is the dish's normal
    time (service-speed.md § 4), null when its cooking time is off or it has none. The view
    passes ``kds_normal_minutes`` (``orders.kitchen_times``) in the context."""

    modifiers = serializers.SerializerMethodField()
    normal_minutes = serializers.SerializerMethodField()

    class Meta(OrderLineSerializer.Meta):
        fields = (*OrderLineSerializer.Meta.fields, "normal_minutes")
        read_only_fields = fields

    def get_modifiers(self, obj: OrderLine) -> list[str]:
        from apps.catalog.modifier_services import modifier_names

        return modifier_names(obj.modifiers)

    def get_normal_minutes(self, obj: OrderLine) -> float | None:
        normals = self.context.get("kds_normal_minutes")
        if normals is None or obj.menu_item_id not in normals:
            # Not passed by the caller: work it out for this ticket once and keep it.
            from apps.orders.kitchen_times import kds_normal_minutes

            if normals is None:
                normals = {}
                if isinstance(self.context, dict):
                    self.context["kds_normal_minutes"] = normals
            normals.update(kds_normal_minutes(obj.order.tenant, [obj.order]))
        return normals.get(obj.menu_item_id)


class OrderSerializer(serializers.ModelSerializer):
    lines = OrderLineSerializer(many=True, read_only=True)
    table_capacity = serializers.SerializerMethodField()
    # table-moves.md — load with ``selectors.with_order_relations`` (no N+1).
    linked_tables = serializers.SerializerMethodField()
    merged_into_id = serializers.UUIDField(read_only=True, allow_null=True)
    merged_into_number = serializers.SerializerMethodField()
    # takeaway-tokens.md: "Token 23" while the order is takeaway, else "".
    token_label = serializers.CharField(read_only=True)
    # staff-sales.md: StaffRef | null (select_related by ``with_order_relations``).
    taken_by = StaffRefSerializer(read_only=True, allow_null=True)

    class Meta:
        model = Order
        fields = (
            "id",
            "number",
            "status",
            "table",
            "table_label",
            "token_number",
            "token_business_date",
            "token_label",
            "table_capacity",
            "linked_tables",
            "merged_into",
            "merged_into_id",
            "merged_into_number",
            "client_uuid",
            "notes",
            "is_parcel",  # packing-charge.md
            "parcel_name",  # takeaway-tokens.md § Parcel contact
            "parcel_phone",
            "taken_by",  # staff-sales.md
            "served_at",  # waiter-rings.md § 2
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

    def get_linked_tables(self, obj: Order) -> list[dict]:
        links = sorted(obj.table_links.all(), key=lambda link: link.created_at)
        return [
            {"id": str(link.table_id), "code": link.table.code}
            for link in links
            if link.table_id != obj.table_id
        ]

    def get_merged_into_number(self, obj: Order) -> str | None:
        if not obj.merged_into_id:
            return None
        target = obj.merged_into
        return target.number if target is not None else None


class KdsOrderSerializer(OrderSerializer):
    lines = KdsOrderLineSerializer(many=True, read_only=True)


class OrderCreateSerializer(ParcelContactFields):
    table_id = serializers.UUIDField(required=False, allow_null=True)
    # Column is 64; without the limit a longer label was a 500 (money safety, slice 1).
    table_label = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=64,
        error_messages={"max_length": "Label can be at most 64 characters."},
    )
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    client_uuid = serializers.UUIDField(required=False, allow_null=True)


class OrderLineCreateSerializer(serializers.Serializer):
    menu_item_id = serializers.UUIDField()
    variant_id = serializers.UUIDField(required=False, allow_null=True)
    # qty > 0 (TKT 5 / BIL 3): a 0 or minus line used to be accepted and lowered the bill.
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
    # Normalised (trim + collapse spaces) and cut at 80 in add_order_line (kitchen-notes.md);
    # 255 (the column) only bounds the raw input.
    kitchen_note = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=255
    )
    seat = serializers.CharField(required=False, allow_blank=True, default="")
    # modifiers.md § Ordering — validated against the item's groups in add_order_line.
    modifier_option_ids = serializers.ListField(
        child=serializers.UUIDField(), required=False, default=list, max_length=200
    )


# --- quick bill (quick-bill.md) ------------------------------------------------------

QUICK_SALE_MAX_LINES = 100
QUICK_SALE_MAX_QTY = Decimal("999")
QUICK_SALE_ACTIONS = ("pay", "bill", "hold")
QUICK_SALE_METHODS = ("cash", "upi", "card")


class QuickSaleLineSerializer(OrderLineCreateSerializer):
    """One cart row: the ``POST /orders/<id>/lines/`` body without ``seat``; qty > 0, ≤ 999."""

    quantity = serializers.DecimalField(
        max_digits=12,
        decimal_places=3,
        default=1,
        min_value=Decimal("0.001"),
        max_value=QUICK_SALE_MAX_QTY,
        error_messages={
            "min_value": "Quantity must be more than 0.",
            "max_value": "Quantity can be at most 999.",
        },
    )
    seat = None  # counter sale: no seats


class QuickSalePaymentSerializer(serializers.Serializer):
    method = serializers.ChoiceField(
        choices=QUICK_SALE_METHODS,
        error_messages={"invalid_choice": "Pay by cash, upi or card."},
    )
    reference = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=64,
        error_messages={"max_length": "Payment reference can be at most 64 characters."},
    )


class QuickSaleDiscountSerializer(serializers.Serializer):
    """Bill discount on a quick sale (quick-bill.md § Discount and split pay)."""

    type = serializers.ChoiceField(
        choices=("percent", "fixed"),
        error_messages={"invalid_choice": "Discount type is percent or fixed."},
    )
    value = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=Decimal("0.01"),
        error_messages={"min_value": "Discount must be more than 0."},
    )
    reason = serializers.CharField(
        max_length=255,
        error_messages={
            "required": "A reason is required for a discount.",
            "blank": "A reason is required for a discount.",
            "max_length": "Reason can be at most 255 characters.",
        },
    )

    def validate(self, attrs):
        if attrs["type"] == "percent" and attrs["value"] > Decimal("100"):
            raise serializers.ValidationError({"value": ["Percent must be at most 100."]})
        attrs["reason"] = attrs["reason"].strip()
        if not attrs["reason"]:
            raise serializers.ValidationError({"reason": ["A reason is required for a discount."]})
        return attrs


class QuickSaleSerializer(ParcelContactFields):
    """``POST /orders/quick-sale/`` body (quick-bill.md § API, § Discount and split pay)."""

    client_uuid = serializers.UUIDField(required=False, allow_null=True)
    lines = QuickSaleLineSerializer(
        many=True,
        min_length=1,
        max_length=QUICK_SALE_MAX_LINES,
        error_messages={
            "required": "Add at least one item.",
            "empty": "Add at least one item.",
            "min_length": "Add at least one item.",
            "max_length": f"A quick bill can have at most {QUICK_SALE_MAX_LINES} rows.",
        },
    )
    action = serializers.ChoiceField(
        choices=QUICK_SALE_ACTIONS,
        error_messages={
            "required": "Send action: pay, bill or hold.",
            "invalid_choice": "Send action: pay, bill or hold.",
        },
    )
    payment = QuickSalePaymentSerializer(required=False, allow_null=True)
    payments = SplitPaymentPartSerializer(many=True, required=False, allow_null=True)
    discount = QuickSaleDiscountSerializer(required=False, allow_null=True)
    expected_total = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False, allow_null=True
    )
    is_parcel = serializers.BooleanField(required=False, default=False)
    table_label = serializers.CharField(
        required=False, allow_blank=True, default="Counter", max_length=64,
        error_messages={"max_length": "Label can be at most 64 characters."},
    )

    def validate_payments(self, value):
        return validate_split_parts(value) if value is not None else value

    def validate(self, attrs):
        action = attrs["action"]
        payment = attrs.get("payment")
        parts = attrs.get("payments")
        if payment and parts:
            raise serializers.ValidationError(
                {"payments": ["Send one payment or split payments, not both."]}
            )
        if action == "pay" and not (payment or parts):
            raise serializers.ValidationError({"payment": ["Pick how the customer pays."]})
        if action != "pay" and (payment or parts):
            key = "payments" if parts else "payment"
            raise serializers.ValidationError(
                {key: [f"Do not send a payment with action {action}."]}
            )
        if attrs.get("discount"):
            if action == "hold":
                raise serializers.ValidationError(
                    {"discount": ["Add the discount on the ticket (Open as ticket bills nothing)."]}
                )
            if not attrs.get("client_uuid"):
                raise serializers.ValidationError(
                    {"client_uuid": ["Send client_uuid with a discount (the approval is bound to it)."]}
                )
        attrs["table_label"] = (attrs.get("table_label") or "").strip() or "Counter"
        return attrs


class QuickAddSerializer(serializers.Serializer):
    """``POST /orders/<id>/quick-add/`` body (quick-bill.md § Add items to a printed bill):
    quick-sale ``lines`` (same rows and limits) + ``print_pre_bill`` (default true)."""

    lines = QuickSaleLineSerializer(
        many=True,
        min_length=1,
        max_length=QUICK_SALE_MAX_LINES,
        error_messages={
            "required": "Add at least one item.",
            "empty": "Add at least one item.",
            "min_length": "Add at least one item.",
            "max_length": f"Add at most {QUICK_SALE_MAX_LINES} rows at a time.",
        },
    )
    print_pre_bill = serializers.BooleanField(required=False, default=True)


# --- open orders screen (quick-bill.md § Open orders screen) ---------------------------


def _money_field():
    return serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)


class BillPreviewSerializer(serializers.Serializer):
    """The bill ``POST /orders/<id>/bill/`` (all lines) would make now
    (``open_orders.bill_previews``); money as 2-place strings like ``Invoice``."""

    subtotal = _money_field()
    line_discount_amount = _money_field()
    no_charge_amount = _money_field()
    packing_charge_amount = _money_field()
    service_charge_amount = _money_field()
    tax_amount = _money_field()
    round_off = _money_field()
    total = _money_field()
    currency_code = serializers.CharField(read_only=True)


class OpenOrderSerializer(OrderSerializer):
    """``GET /orders/open/`` row: ``Order`` + ``bill_preview`` (set on each order by the
    view; ``None`` when nothing is billable)."""

    bill_preview = serializers.SerializerMethodField()

    class Meta(OrderSerializer.Meta):
        fields = (*OrderSerializer.Meta.fields, "bill_preview")
        read_only_fields = fields

    def get_bill_preview(self, obj: Order) -> dict | None:
        preview = getattr(obj, "bill_preview", None)
        return BillPreviewSerializer(preview).data if preview is not None else None


class OrderTotalsSerializer(serializers.Serializer):
    """``GET /orders/totals/`` row (``open_orders.order_totals``; quick-bill.md § Bill preview
    and table totals): money still to come from an active order, as 2-place strings."""

    order_id = serializers.UUIDField(read_only=True)
    unbilled_total = _money_field()
    bill_due = _money_field()
    bill_printed = serializers.BooleanField(read_only=True)
    currency_code = serializers.CharField(read_only=True)


CHECKOUT_ACTIONS = ("pay", "bill")


class CheckoutSerializer(serializers.Serializer):
    """``POST /orders/<id>/checkout/`` body: ``action`` pay / bill, ``payment`` (pay only)
    and the ``expected_total`` the card showed (required)."""

    action = serializers.ChoiceField(
        choices=CHECKOUT_ACTIONS,
        error_messages={
            "required": "Send action: pay or bill.",
            "null": "Send action: pay or bill.",
            "invalid_choice": "Send action: pay or bill.",
        },
    )
    payment = QuickSalePaymentSerializer(required=False, allow_null=True)
    expected_total = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        error_messages={
            "required": "Send expected_total: the total the screen showed.",
            "null": "Send expected_total: the total the screen showed.",
        },
    )

    def validate(self, attrs):
        payment = attrs.get("payment")
        if attrs["action"] == "pay" and not payment:
            raise serializers.ValidationError({"payment": ["Pick how the customer pays."]})
        if attrs["action"] == "bill" and payment:
            raise serializers.ValidationError(
                {"payment": ["Do not send a payment with action bill."]}
            )
        return attrs


class OrderContactSerializer(ParcelContactFields):
    """``POST /orders/<id>/contact/`` (takeaway-tokens.md § Parcel contact): both fields;
    "" (or left out) clears one."""


class OrderParcelSerializer(serializers.Serializer):
    """``POST /orders/<id>/parcel/`` (packing-charge.md)."""

    is_parcel = serializers.BooleanField(
        error_messages={"required": "Send is_parcel (true or false)."}
    )


class LineStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=OrderLine.Status.choices)


class LineSeatSerializer(serializers.Serializer):
    seat = serializers.CharField(required=False, allow_blank=True, default="")


class LineNoteSerializer(serializers.Serializer):
    """``POST /orders/lines/<id>/note/`` (kitchen-notes.md). ``""`` clears the note."""

    kitchen_note = serializers.CharField(
        allow_blank=True,
        max_length=255,  # raw input bound; the service normalises and cuts at 80
        error_messages={
            "required": "Send kitchen_note (an empty note clears it).",
            "null": "Send kitchen_note (an empty note clears it).",
            "max_length": "Kitchen note is too long.",
        },
    )


class LineQuantitySerializer(serializers.Serializer):
    quantity = serializers.DecimalField(
        max_digits=12, decimal_places=3, min_value=Decimal("0.001")
    )
    # Required (≥3 chars) only when lowering a line already sent to the kitchen.
    reason = serializers.CharField(required=False, allow_blank=True, max_length=255)


class LineDiscountSerializer(serializers.Serializer):
    """``POST /orders/lines/<id>/discount/`` (line-discounts.md). Kind / range / reason rules
    live in ``billing.line_discounts.clean_line_discount`` (staff-readable messages)."""

    discount_type = serializers.CharField(
        max_length=16,
        error_messages={"required": "Pick none, percent, fixed or nc (complimentary).",
                        "blank": "Pick none, percent, fixed or nc (complimentary)."},
    )
    discount_value = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, max_length=32
    )
    reason = serializers.CharField(required=False, allow_blank=True, allow_null=True, max_length=1000)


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


# --- table moves (table-moves.md) ---------------------------------------------------

class MoveTableSerializer(serializers.Serializer):
    table_id = serializers.UUIDField(
        error_messages={"required": "Pick a table.", "null": "Pick a table.", "invalid": "Pick a table."}
    )


class MergeOrdersSerializer(serializers.Serializer):
    order_ids = serializers.ListField(
        child=serializers.UUIDField(),
        min_length=1,
        max_length=5,
        error_messages={
            "required": "Pick 1 to 5 tickets to merge.",
            "min_length": "Pick 1 to 5 tickets to merge.",
            "max_length": "Pick 1 to 5 tickets to merge.",
            "empty": "Pick 1 to 5 tickets to merge.",
        },
    )

    def validate_order_ids(self, value):
        if len(set(value)) != len(value):
            raise serializers.ValidationError("Each ticket can be merged only once.")
        return value


class MoveLinesSerializer(serializers.Serializer):
    line_ids = serializers.ListField(
        child=serializers.UUIDField(),
        min_length=1,
        max_length=200,
        error_messages={
            "required": "Pick the items to move.",
            "min_length": "Pick the items to move.",
            "empty": "Pick the items to move.",
            "max_length": "Move at most 200 items at a time.",
        },
    )
    to_order_id = serializers.UUIDField(required=False, allow_null=True)
    to_table_id = serializers.UUIDField(required=False, allow_null=True)

    def validate_line_ids(self, value):
        if len(set(value)) != len(value):
            raise serializers.ValidationError("Each item can be picked only once.")
        return value

    def validate(self, attrs):
        if bool(attrs.get("to_order_id")) == bool(attrs.get("to_table_id")):
            raise serializers.ValidationError(
                "Pick either a ticket or a free table to move the items to."
            )
        return attrs


# --- remove items from a printed bill (quick-bill.md § Remove items from a printed bill) ---


REMOVE_REASON_REQUIRED = "Say why the items come off."
REMOVE_REASON_SHORT = "Reason must be at least 3 characters."


def _unique_bill_rows(value):
    """Each bill row at most once in a removal (quick-remove ``lines``, quick-edit ``remove``)."""
    ids = [row["invoice_line_id"] for row in value]
    if len(set(ids)) != len(ids):
        raise serializers.ValidationError("Each item can be picked only once.")
    return value


class QuickRemoveLineSerializer(serializers.Serializer):
    """One bill row and how many to take off (> 0; the service checks ≤ the row's qty)."""

    invoice_line_id = serializers.UUIDField(
        error_messages={"required": "Pick the item to remove.", "invalid": "Unknown bill item."}
    )
    quantity = serializers.DecimalField(
        max_digits=12,
        decimal_places=3,
        min_value=Decimal("0.001"),
        max_value=QUICK_SALE_MAX_QTY,
        error_messages={
            "required": "Send how many to remove.",
            "min_value": "Quantity must be more than 0.",
            "max_value": "Quantity can be at most 999.",
        },
    )


class QuickRemoveSerializer(serializers.Serializer):
    """``POST /orders/<id>/quick-remove/`` body: bill rows + quantities, a reason (3–255)
    and ``print_pre_bill`` (default true)."""

    lines = QuickRemoveLineSerializer(
        many=True,
        min_length=1,
        max_length=QUICK_SALE_MAX_LINES,
        error_messages={
            "required": "Pick at least one item to remove.",
            "empty": "Pick at least one item to remove.",
            "min_length": "Pick at least one item to remove.",
            "max_length": f"Remove at most {QUICK_SALE_MAX_LINES} rows at a time.",
        },
    )
    reason = serializers.CharField(
        max_length=255,
        error_messages={
            "required": REMOVE_REASON_REQUIRED,
            "blank": REMOVE_REASON_REQUIRED,
            "max_length": "Reason can be at most 255 characters.",
        },
    )
    print_pre_bill = serializers.BooleanField(required=False, default=True)

    def validate_lines(self, value):
        return _unique_bill_rows(value)

    def validate_reason(self, value):
        value = value.strip()
        if len(value) < 3:
            raise serializers.ValidationError(REMOVE_REASON_SHORT)
        return value


# --- cancel several sent dishes together (void-line.md) ------------------------------------


class CancelItemsLineSerializer(serializers.Serializer):
    """``quantity`` plates to cancel ``of`` the quantity on the cashier's screen."""

    line_id = serializers.UUIDField()
    quantity = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=Decimal("0.001"))
    of = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=Decimal("0.001"))


class CancelItemsSerializer(serializers.Serializer):
    lines = CancelItemsLineSerializer(
        many=True,
        min_length=1,
        max_length=QUICK_SALE_MAX_LINES,
        error_messages={"min_length": "Pick at least one item to cancel."},
    )
    reason = serializers.CharField(
        max_length=255,
        error_messages={"required": "Say why the items are cancelled.",
                        "blank": "Say why the items are cancelled."},
    )

    def validate_lines(self, value):
        ids = [row["line_id"] for row in value]
        if len(set(ids)) != len(ids):
            raise serializers.ValidationError("Each item can be picked only once.")
        return value

    def validate_reason(self, value):
        value = value.strip()
        if len(value) < 3:
            raise serializers.ValidationError(REMOVE_REASON_SHORT)
        return value


# --- edit items on a printed bill (quick-bill.md § Edit items on a printed bill) ---------


class QuickEditSerializer(serializers.Serializer):
    """``POST /orders/<id>/quick-edit/`` body: ``add`` (quick-sale rows) and/or ``remove``
    (quick-remove rows), ``reason`` (3–255, required when ``remove`` has rows) and
    ``print_pre_bill`` (default true). At least one row in either list."""

    add = QuickSaleLineSerializer(
        many=True,
        required=False,
        default=list,
        max_length=QUICK_SALE_MAX_LINES,
        error_messages={"max_length": f"Add at most {QUICK_SALE_MAX_LINES} rows at a time."},
    )
    remove = QuickRemoveLineSerializer(
        many=True,
        required=False,
        default=list,
        max_length=QUICK_SALE_MAX_LINES,
        error_messages={"max_length": f"Remove at most {QUICK_SALE_MAX_LINES} rows at a time."},
    )
    # Checked in ``validate``: only a removal needs (and uses) it.
    reason = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
        default="",
        max_length=255,
        error_messages={"max_length": "Reason can be at most 255 characters."},
    )
    print_pre_bill = serializers.BooleanField(required=False, default=True)

    def validate_remove(self, value):
        return _unique_bill_rows(value)

    def validate(self, attrs):
        if not attrs.get("add") and not attrs.get("remove"):
            raise serializers.ValidationError("Add or take off at least one item.")
        reason = (attrs.get("reason") or "").strip()
        if attrs.get("remove"):
            if not reason:
                raise serializers.ValidationError({"reason": [REMOVE_REASON_REQUIRED]})
            if len(reason) < 3:
                raise serializers.ValidationError({"reason": [REMOVE_REASON_SHORT]})
        attrs["reason"] = reason
        return attrs
