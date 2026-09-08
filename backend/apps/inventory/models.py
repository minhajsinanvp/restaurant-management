"""Inventory models — see docs/v2/types/inventory.md."""
from __future__ import annotations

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
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "branch", "sku"],
                name="inventory_stockitem_tenant_branch_sku_uniq",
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

    def __str__(self) -> str:
        return f"{self.kind}:{self.stock_item_id}:{self.qty_delta}"


class RecipeComponent(TenantAwareModel):
    """Stock consumed per 1× MenuItem sale (base item; variants later)."""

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
