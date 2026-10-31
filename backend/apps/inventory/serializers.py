from __future__ import annotations

from decimal import Decimal

from rest_framework import serializers

from apps.inventory.models import (
    PurchaseOrder,
    PurchaseOrderLine,
    RecipeComponent,
    StockItem,
    StockMovement,
    StockReceive,
    StockReceiveLine,
    StockTransfer,
    StockTransferLine,
    Supplier,
)


class SupplierSerializer(serializers.ModelSerializer):
    class Meta:
        model = Supplier
        fields = (
            "id",
            "name",
            "code",
            "phone",
            "email",
            "gstin",
            "address",
            "contact_person",
            "notes",
            "is_active",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class SupplierCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=255)
    code = serializers.SlugField(required=False, allow_blank=True, max_length=64)
    phone = serializers.CharField(required=False, allow_blank=True, max_length=32)
    email = serializers.EmailField(required=False, allow_blank=True)
    gstin = serializers.CharField(required=False, allow_blank=True, max_length=20)
    address = serializers.CharField(required=False, allow_blank=True, max_length=512)
    contact_person = serializers.CharField(
        required=False, allow_blank=True, max_length=128
    )
    notes = serializers.CharField(required=False, allow_blank=True, max_length=512)


class SupplierUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(required=False, max_length=255)
    code = serializers.SlugField(required=False, allow_blank=True, max_length=64)
    phone = serializers.CharField(required=False, allow_blank=True, max_length=32)
    email = serializers.EmailField(required=False, allow_blank=True)
    gstin = serializers.CharField(required=False, allow_blank=True, max_length=20)
    address = serializers.CharField(required=False, allow_blank=True, max_length=512)
    contact_person = serializers.CharField(
        required=False, allow_blank=True, max_length=128
    )
    notes = serializers.CharField(required=False, allow_blank=True, max_length=512)
    is_active = serializers.BooleanField(required=False)


class StockItemSerializer(serializers.ModelSerializer):
    is_low_stock = serializers.BooleanField(read_only=True)

    class Meta:
        model = StockItem
        fields = (
            "id",
            "name",
            "sku",
            "unit",
            "qty_on_hand",
            "reorder_level",
            "cost_per_unit",
            "currency_code",
            "is_active",
            "is_low_stock",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "sku", "created_at", "updated_at")


class StockItemCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=255)
    unit = serializers.CharField(required=False, max_length=16, default="pcs")
    sku = serializers.CharField(required=False, allow_blank=True, max_length=64)
    qty_on_hand = serializers.DecimalField(
        max_digits=14, decimal_places=3, required=False, default=0
    )
    reorder_level = serializers.DecimalField(
        max_digits=14, decimal_places=3, required=False, default=0
    )
    cost_per_unit = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False, allow_null=True
    )
    currency_code = serializers.CharField(required=False, max_length=3)


class StockItemUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=255, required=False)
    unit = serializers.CharField(max_length=16, required=False)
    reorder_level = serializers.DecimalField(
        max_digits=14, decimal_places=3, required=False
    )
    cost_per_unit = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False, allow_null=True
    )
    is_active = serializers.BooleanField(required=False)


class StockAdjustSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=StockMovement.Kind.choices)
    qty_delta = serializers.DecimalField(max_digits=14, decimal_places=3)
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class StockMovementSerializer(serializers.ModelSerializer):
    stock_item_name = serializers.CharField(source="stock_item.name", read_only=True)
    stock_item_sku = serializers.CharField(source="stock_item.sku", read_only=True)
    stock_item_unit = serializers.CharField(source="stock_item.unit", read_only=True)

    class Meta:
        model = StockMovement
        fields = (
            "id",
            "stock_item",
            "stock_item_name",
            "stock_item_sku",
            "stock_item_unit",
            "kind",
            "qty_delta",
            "qty_after",
            "reason",
            "waste_category",
            "request_id",
            "created_at",
        )
        read_only_fields = fields


class WasteLogSerializer(serializers.ModelSerializer):
    stock_item_name = serializers.CharField(source="stock_item.name", read_only=True)
    stock_item_sku = serializers.CharField(source="stock_item.sku", read_only=True)
    stock_item_unit = serializers.CharField(source="stock_item.unit", read_only=True)
    qty = serializers.SerializerMethodField()
    category = serializers.CharField(source="waste_category", read_only=True)
    notes = serializers.CharField(source="reason", read_only=True)
    estimated_cost = serializers.SerializerMethodField()
    currency_code = serializers.CharField(
        source="stock_item.currency_code", read_only=True
    )

    class Meta:
        model = StockMovement
        fields = (
            "id",
            "stock_item",
            "stock_item_name",
            "stock_item_sku",
            "stock_item_unit",
            "qty",
            "qty_after",
            "category",
            "notes",
            "estimated_cost",
            "currency_code",
            "created_at",
        )
        read_only_fields = fields

    def get_qty(self, obj: StockMovement):
        return f"{abs(obj.qty_delta):.3f}"

    def get_estimated_cost(self, obj: StockMovement):
        from apps.inventory.services import waste_estimated_cost

        return str(waste_estimated_cost(movement=obj))


class WasteLogCreateSerializer(serializers.Serializer):
    stock_item_id = serializers.UUIDField()
    qty = serializers.DecimalField(
        max_digits=14, decimal_places=3, min_value=Decimal("0.001")
    )
    category = serializers.ChoiceField(choices=StockMovement.WasteCategory.choices)
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class RecipeComponentSerializer(serializers.ModelSerializer):
    menu_item_name = serializers.CharField(source="menu_item.name", read_only=True)
    stock_item_name = serializers.CharField(source="stock_item.name", read_only=True)
    stock_item_sku = serializers.CharField(source="stock_item.sku", read_only=True)
    # The recipe form's cost and removed-stock note (inventory.md § Recipe per dish).
    stock_item_unit = serializers.CharField(source="stock_item.unit", read_only=True)
    stock_item_cost_per_unit = serializers.DecimalField(
        source="stock_item.cost_per_unit", max_digits=12, decimal_places=2, read_only=True
    )
    stock_item_is_active = serializers.BooleanField(source="stock_item.is_active", read_only=True)

    class Meta:
        model = RecipeComponent
        fields = (
            "id",
            "menu_item",
            "menu_item_name",
            "stock_item",
            "stock_item_name",
            "stock_item_sku",
            "stock_item_unit",
            "stock_item_cost_per_unit",
            "stock_item_is_active",
            "qty_per_sale",
        )
        read_only_fields = ("id",)


RECIPE_QTY_MIN = Decimal("0.001")
RECIPE_QTY_MAX = Decimal("99999")
RECIPE_MAX_ROWS = 50


def _recipe_qty_field():
    return serializers.DecimalField(
        max_digits=14, decimal_places=3, min_value=RECIPE_QTY_MIN, max_value=RECIPE_QTY_MAX
    )


class RecipeComponentCreateSerializer(serializers.Serializer):
    menu_item_id = serializers.UUIDField()
    stock_item_id = serializers.UUIDField()
    qty_per_sale = _recipe_qty_field()


class RecipeRowSerializer(serializers.Serializer):
    stock_item_id = serializers.UUIDField()
    qty_per_sale = _recipe_qty_field()


class RecipeSaveSerializer(serializers.Serializer):
    """PUT /inventory/recipes/<menu_item_id>/ — inventory.md § Recipe per dish."""

    components = RecipeRowSerializer(many=True, allow_empty=False, max_length=RECIPE_MAX_ROWS)

    def validate_components(self, rows):
        ids = [row["stock_item_id"] for row in rows]
        if len(ids) != len(set(ids)):
            raise serializers.ValidationError("Each ingredient can be in the recipe only once.")
        return rows


class StockReceiveLineSerializer(serializers.ModelSerializer):
    stock_item_name = serializers.CharField(source="stock_item.name", read_only=True)
    stock_item_sku = serializers.CharField(source="stock_item.sku", read_only=True)
    stock_item_unit = serializers.CharField(source="stock_item.unit", read_only=True)

    class Meta:
        model = StockReceiveLine
        fields = (
            "id",
            "stock_item",
            "stock_item_name",
            "stock_item_sku",
            "stock_item_unit",
            "qty",
            "unit_cost",
            "movement_id",
        )
        read_only_fields = fields


class StockReceiveSerializer(serializers.ModelSerializer):
    branch_code = serializers.CharField(source="branch.code", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    supplier_id = serializers.UUIDField(read_only=True, allow_null=True)
    supplier_code = serializers.SerializerMethodField()
    purchase_order_id = serializers.UUIDField(read_only=True, allow_null=True)
    purchase_order_number = serializers.SerializerMethodField()
    lines = StockReceiveLineSerializer(many=True, read_only=True)
    line_count = serializers.SerializerMethodField()
    estimated_total = serializers.SerializerMethodField()

    class Meta:
        model = StockReceive
        fields = (
            "id",
            "number",
            "branch_id",
            "branch_code",
            "branch_name",
            "supplier_id",
            "supplier_code",
            "supplier_name",
            "purchase_order_id",
            "purchase_order_number",
            "reference",
            "notes",
            "received_at",
            "line_count",
            "estimated_total",
            "lines",
            "created_at",
        )
        read_only_fields = fields

    def get_supplier_code(self, obj: StockReceive) -> str | None:
        return obj.supplier.code if obj.supplier_id else None

    def get_purchase_order_number(self, obj: StockReceive) -> str | None:
        return obj.purchase_order.number if obj.purchase_order_id else None

    def get_line_count(self, obj: StockReceive) -> int:
        if hasattr(obj, "_prefetched_objects_cache") and "lines" in obj._prefetched_objects_cache:
            return len(obj.lines.all())
        return obj.lines.count()

    def get_estimated_total(self, obj: StockReceive) -> str:
        total = Decimal("0.00")
        for line in obj.lines.all():
            if line.unit_cost is not None:
                total += (line.qty * line.unit_cost).quantize(Decimal("0.01"))
        return str(total)


class StockReceiveLineCreateSerializer(serializers.Serializer):
    stock_item_id = serializers.UUIDField()
    qty = serializers.DecimalField(
        max_digits=14, decimal_places=3, min_value=Decimal("0.001")
    )
    unit_cost = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        required=False,
        allow_null=True,
        min_value=Decimal("0"),
    )


class StockReceiveCreateSerializer(serializers.Serializer):
    purchase_order_id = serializers.UUIDField(required=False, allow_null=True)
    supplier_id = serializers.UUIDField(required=False, allow_null=True)
    supplier_name = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=255
    )
    reference = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=128
    )
    notes = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=512
    )
    received_at = serializers.DateTimeField(required=False, allow_null=True)
    lines = StockReceiveLineCreateSerializer(many=True, allow_empty=False)


class PurchaseOrderLineSerializer(serializers.ModelSerializer):
    stock_item_name = serializers.CharField(source="stock_item.name", read_only=True)
    stock_item_sku = serializers.CharField(source="stock_item.sku", read_only=True)
    stock_item_unit = serializers.CharField(source="stock_item.unit", read_only=True)
    qty_remaining = serializers.SerializerMethodField()

    class Meta:
        model = PurchaseOrderLine
        fields = (
            "id",
            "stock_item_id",
            "stock_item_name",
            "stock_item_sku",
            "stock_item_unit",
            "qty_ordered",
            "qty_received",
            "qty_remaining",
            "unit_cost",
        )
        read_only_fields = fields

    def get_qty_remaining(self, obj: PurchaseOrderLine) -> str:
        return str(obj.qty_remaining)


class PurchaseOrderSerializer(serializers.ModelSerializer):
    branch_code = serializers.CharField(source="branch.code", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    supplier_id = serializers.UUIDField(read_only=True)
    supplier_name = serializers.CharField(source="supplier.name", read_only=True)
    supplier_code = serializers.CharField(source="supplier.code", read_only=True)
    lines = PurchaseOrderLineSerializer(many=True, read_only=True)
    line_count = serializers.SerializerMethodField()

    class Meta:
        model = PurchaseOrder
        fields = (
            "id",
            "number",
            "status",
            "branch_id",
            "branch_code",
            "branch_name",
            "supplier_id",
            "supplier_name",
            "supplier_code",
            "expected_at",
            "notes",
            "reference",
            "ordered_at",
            "line_count",
            "lines",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_line_count(self, obj: PurchaseOrder) -> int:
        if hasattr(obj, "_prefetched_objects_cache") and "lines" in obj._prefetched_objects_cache:
            return len(obj.lines.all())
        return obj.lines.count()


class PurchaseOrderLineCreateSerializer(serializers.Serializer):
    stock_item_id = serializers.UUIDField()
    qty_ordered = serializers.DecimalField(
        max_digits=14, decimal_places=3, min_value=Decimal("0.001")
    )
    unit_cost = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        required=False,
        allow_null=True,
        min_value=Decimal("0"),
    )


class PurchaseOrderCreateSerializer(serializers.Serializer):
    supplier_id = serializers.UUIDField()
    expected_at = serializers.DateField(required=False, allow_null=True)
    notes = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=512
    )
    reference = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=128
    )
    lines = PurchaseOrderLineCreateSerializer(many=True, allow_empty=False)


class StockTransferLineSerializer(serializers.ModelSerializer):
    from_stock_item_name = serializers.CharField(
        source="from_stock_item.name", read_only=True
    )
    from_stock_item_sku = serializers.CharField(
        source="from_stock_item.sku", read_only=True
    )
    from_stock_item_unit = serializers.CharField(
        source="from_stock_item.unit", read_only=True
    )

    class Meta:
        model = StockTransferLine
        fields = (
            "id",
            "from_stock_item",
            "from_stock_item_name",
            "from_stock_item_sku",
            "from_stock_item_unit",
            "to_stock_item",
            "qty",
            "out_movement_id",
            "in_movement_id",
        )
        read_only_fields = fields


class StockTransferSerializer(serializers.ModelSerializer):
    from_branch_code = serializers.CharField(source="from_branch.code", read_only=True)
    from_branch_name = serializers.CharField(source="from_branch.name", read_only=True)
    to_branch_code = serializers.CharField(source="to_branch.code", read_only=True)
    to_branch_name = serializers.CharField(source="to_branch.name", read_only=True)
    lines = StockTransferLineSerializer(many=True, read_only=True)
    line_count = serializers.SerializerMethodField()

    class Meta:
        model = StockTransfer
        fields = (
            "id",
            "number",
            "from_branch_id",
            "from_branch_code",
            "from_branch_name",
            "to_branch_id",
            "to_branch_code",
            "to_branch_name",
            "notes",
            "transferred_at",
            "line_count",
            "lines",
            "created_at",
        )
        read_only_fields = fields

    def get_line_count(self, obj: StockTransfer) -> int:
        if (
            hasattr(obj, "_prefetched_objects_cache")
            and "lines" in obj._prefetched_objects_cache
        ):
            return len(obj.lines.all())
        return obj.lines.count()


class StockTransferLineCreateSerializer(serializers.Serializer):
    stock_item_id = serializers.UUIDField()
    qty = serializers.DecimalField(
        max_digits=14, decimal_places=3, min_value=Decimal("0.001")
    )


class StockTransferCreateSerializer(serializers.Serializer):
    from_branch_id = serializers.UUIDField()
    to_branch_id = serializers.UUIDField()
    notes = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=512
    )
    transferred_at = serializers.DateTimeField(required=False, allow_null=True)
    lines = StockTransferLineCreateSerializer(many=True, allow_empty=False)
