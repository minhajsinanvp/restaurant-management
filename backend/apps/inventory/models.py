"""Inventory models — see docs/v2/types/inventory.md."""
from __future__ import annotations

from decimal import Decimal

from django.db import models

from apps.core.models import TenantAwareModel


class StockItem(TenantAwareModel):
    branch = models.ForeignKey(
        "core.Branch",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="stock_items",
    )
    name = models.CharField(max_length=255)
    sku = models.SlugField(max_length=64)
    unit = models.CharField(max_length=16, default="pcs")
    qty_on_hand = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    reorder_level = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    cost_per_unit = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    currency_code = models.CharField(max_length=3, default="INR")
    # Part left to cook with after cleaning / peeling (onion 85, chicken 75); recipes are in
    # usable units, so cost per usable unit = cost_per_unit ÷ (usable_pct / 100)
    # (production-vs-sales.md § Stock item: usable %).
    usable_pct = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal("100"), db_default=Decimal("100")
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "branch", "sku"],
                name="inventory_stockitem_tenant_branch_sku_uniq",
            ),
            models.CheckConstraint(
                condition=models.Q(usable_pct__gte=1) & models.Q(usable_pct__lte=100),
                name="inventory_stockitem_usable_pct_range",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.tenant.slug}:{self.sku}"

    @property
    def is_low_stock(self) -> bool:
        return self.qty_on_hand <= self.reorder_level


class StockMovement(TenantAwareModel):
    class Kind(models.TextChoices):
        RECEIVE = "receive", "Receive"
        ADJUST = "adjust", "Adjust"
        SALE_DEDUCT = "sale_deduct", "Sale deduct"
        WASTE = "waste", "Waste"
        TRANSFER_OUT = "transfer_out", "Transfer out"
        TRANSFER_IN = "transfer_in", "Transfer in"

    class WasteCategory(models.TextChoices):
        EXPIRED = "expired", "Expired"
        SPOILED = "spoiled", "Spoiled"
        PREP = "prep", "Prep"
        PLATE = "plate", "Plate"
        OTHER = "other", "Other"

    stock_item = models.ForeignKey(
        StockItem, on_delete=models.CASCADE, related_name="movements"
    )
    kind = models.CharField(max_length=16, choices=Kind.choices)
    qty_delta = models.DecimalField(max_digits=14, decimal_places=3)
    qty_after = models.DecimalField(max_digits=14, decimal_places=3)
    reason = models.CharField(max_length=255, blank=True, default="")
    waste_category = models.CharField(
        max_length=16,
        choices=WasteCategory.choices,
        blank=True,
        default="",
    )
    request_id = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        ordering = ["-created_at"]
        # selectors.list_movements (newest first, optional stock_item / kind) and list_waste
        # (kind=waste + created_at window).
        indexes = [
            models.Index(fields=["tenant", "created_at"], name="inv_move_t_created"),
            models.Index(fields=["tenant", "stock_item", "created_at"], name="inv_move_t_item_created"),
            models.Index(fields=["tenant", "kind", "created_at"], name="inv_move_t_kind_created"),
        ]

    def __str__(self) -> str:
        return f"{self.kind}:{self.stock_item_id}:{self.qty_delta}"


class RecipeComponent(TenantAwareModel):
    """LEGACY (removed 2026-12-12, production-vs-sales.md § Old recipe removed): no screen, API
    or sale reads or writes it; rows are kept only. Recipes now live in
    ``apps.production.ProductionRecipeLine``."""

    menu_item = models.ForeignKey(
        "catalog.MenuItem",
        on_delete=models.CASCADE,
        related_name="recipe_components",
    )
    stock_item = models.ForeignKey(
        StockItem, on_delete=models.PROTECT, related_name="recipe_links"
    )
    qty_per_sale = models.DecimalField(max_digits=14, decimal_places=3)

    class Meta:
        ordering = ["menu_item_id", "stock_item_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["menu_item", "stock_item"],
                name="inventory_recipe_menu_stock_uniq",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.menu_item_id}→{self.stock_item_id}"


class Supplier(TenantAwareModel):
    """Vendor master — docs/v2/types/suppliers.md."""

    name = models.CharField(max_length=255)
    code = models.SlugField(max_length=64)
    phone = models.CharField(max_length=32, blank=True, default="")
    email = models.EmailField(blank=True, default="")
    gstin = models.CharField(max_length=20, blank=True, default="")
    address = models.CharField(max_length=512, blank=True, default="")
    contact_person = models.CharField(max_length=128, blank=True, default="")
    notes = models.CharField(max_length=512, blank=True, default="")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "code"],
                name="inventory_supplier_tenant_code_uniq",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.tenant.slug}:{self.code}"


class PurchaseOrder(TenantAwareModel):
    """Purchase order — docs/v2/types/purchase-orders.md."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        ORDERED = "ordered", "Ordered"
        PARTIAL = "partial", "Partial"
        RECEIVED = "received", "Received"
        CANCELLED = "cancelled", "Cancelled"

    branch = models.ForeignKey(
        "core.Branch",
        on_delete=models.PROTECT,
        related_name="purchase_orders",
    )
    supplier = models.ForeignKey(
        Supplier,
        on_delete=models.PROTECT,
        related_name="purchase_orders",
    )
    number = models.CharField(max_length=32)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.DRAFT
    )
    expected_at = models.DateField(null=True, blank=True)
    notes = models.CharField(max_length=512, blank=True, default="")
    reference = models.CharField(max_length=128, blank=True, default="")
    ordered_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        "core.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="purchase_orders",
    )

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "number"],
                name="inventory_purchaseorder_tenant_number_uniq",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.tenant.slug}:{self.number}"


class PurchaseOrderLine(TenantAwareModel):
    purchase_order = models.ForeignKey(
        PurchaseOrder, on_delete=models.CASCADE, related_name="lines"
    )
    stock_item = models.ForeignKey(
        StockItem, on_delete=models.PROTECT, related_name="purchase_order_lines"
    )
    qty_ordered = models.DecimalField(max_digits=14, decimal_places=3)
    qty_received = models.DecimalField(max_digits=14, decimal_places=3, default=0)
    unit_cost = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["purchase_order", "stock_item"],
                name="inventory_poline_po_stock_uniq",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.purchase_order_id}:{self.stock_item_id}"

    @property
    def qty_remaining(self):
        from decimal import Decimal

        rem = self.qty_ordered - self.qty_received
        return rem if rem > 0 else Decimal("0")


class StockReceive(TenantAwareModel):
    """Vendor delivery / purchase batch — docs/v2/types/stock-receive.md."""

    branch = models.ForeignKey(
        "core.Branch",
        on_delete=models.PROTECT,
        related_name="stock_receives",
    )
    number = models.CharField(max_length=32)
    supplier = models.ForeignKey(
        Supplier,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="receives",
    )
    supplier_name = models.CharField(max_length=255, blank=True, default="")
    purchase_order = models.ForeignKey(
        PurchaseOrder,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="receives",
    )
    reference = models.CharField(max_length=128, blank=True, default="")
    notes = models.CharField(max_length=512, blank=True, default="")
    received_at = models.DateTimeField()
    created_by = models.ForeignKey(
        "core.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="stock_receives",
    )

    class Meta:
        ordering = ["-received_at", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "number"],
                name="inventory_stockreceive_tenant_number_uniq",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.tenant.slug}:{self.number}"


class StockReceiveLine(TenantAwareModel):
    receive = models.ForeignKey(
        StockReceive, on_delete=models.CASCADE, related_name="lines"
    )
    stock_item = models.ForeignKey(
        StockItem, on_delete=models.PROTECT, related_name="receive_lines"
    )
    qty = models.DecimalField(max_digits=14, decimal_places=3)
    unit_cost = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    movement = models.OneToOneField(
        StockMovement,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="receive_line",
    )

    class Meta:
        ordering = ["created_at"]

    def __str__(self) -> str:
        return f"{self.receive_id}:{self.stock_item_id}:{self.qty}"


class StockTransfer(TenantAwareModel):
    """Move stock between branches — docs/v2/types/stock-transfer.md."""

    from_branch = models.ForeignKey(
        "core.Branch",
        on_delete=models.PROTECT,
        related_name="stock_transfers_out",
    )
    to_branch = models.ForeignKey(
        "core.Branch",
        on_delete=models.PROTECT,
        related_name="stock_transfers_in",
    )
    number = models.CharField(max_length=32)
    notes = models.CharField(max_length=512, blank=True, default="")
    transferred_at = models.DateTimeField()
    created_by = models.ForeignKey(
        "core.User",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="stock_transfers",
    )

    class Meta:
        ordering = ["-transferred_at", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "number"],
                name="inventory_stocktransfer_tenant_number_uniq",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.tenant.slug}:{self.number}"


class StockTransferLine(TenantAwareModel):
    transfer = models.ForeignKey(
        StockTransfer, on_delete=models.CASCADE, related_name="lines"
    )
    from_stock_item = models.ForeignKey(
        StockItem, on_delete=models.PROTECT, related_name="transfer_lines_out"
    )
    to_stock_item = models.ForeignKey(
        StockItem, on_delete=models.PROTECT, related_name="transfer_lines_in"
    )
    qty = models.DecimalField(max_digits=14, decimal_places=3)
    out_movement = models.OneToOneField(
        StockMovement,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="transfer_line_out",
    )
    in_movement = models.OneToOneField(
        StockMovement,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="transfer_line_in",
    )

    class Meta:
        ordering = ["created_at"]

    def __str__(self) -> str:
        return f"{self.transfer_id}:{self.from_stock_item_id}:{self.qty}"
