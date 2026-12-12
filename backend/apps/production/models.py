"""Production vs Sales models — docs/v2/types/production-vs-sales.md.

Slice 1 (setup): how a dish is made, its fixed extra cost, and its recipe (a range per
ingredient, per size). The old ``inventory.RecipeComponent`` is no longer read or written;
its rows stay in the database only.
"""
from __future__ import annotations

from decimal import Decimal

from django.db import models
from django.db.models import F, Q

from apps.core.models import TenantAwareModel

QTY_MIN = Decimal("0.001")
QTY_MAX = Decimal("99999")
EXTRA_COST_MAX = Decimal("99999")
MAX_LINES = 80  # all sizes of one dish together


class ProductionDish(TenantAwareModel):
    """Per-dish Production settings (one row per menu item, made on the first save)."""

    class MakeMode(models.TextChoices):
        PIECE = "piece", "One by one"
        POT = "pot", "Pot dish"

    menu_item = models.OneToOneField(
        "catalog.MenuItem", on_delete=models.CASCADE, related_name="production"
    )
    make_mode = models.CharField(max_length=8, choices=MakeMode.choices, default=MakeMode.PIECE)
    # Fixed cost per plate the recipe does not list (house masala…); × the size's share.
    extra_cost_per_sale = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(extra_cost_per_sale__gte=0), name="production_dish_extra_cost_gte_0"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.menu_item_id}:{self.make_mode}"


class ProductionRecipeLine(TenantAwareModel):
    """Usable stock one plate uses, as a range. ``variant`` null = the base / small size;
    a size with its own lines uses them instead of base × ``MenuItemVariant.recipe_share``."""

    menu_item = models.ForeignKey(
        "catalog.MenuItem", on_delete=models.CASCADE, related_name="production_recipe_lines"
    )
    variant = models.ForeignKey(
        "catalog.MenuItemVariant",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="production_recipe_lines",
    )
    stock_item = models.ForeignKey(
        "inventory.StockItem", on_delete=models.PROTECT, related_name="production_recipe_lines"
    )
    qty_min = models.DecimalField(max_digits=14, decimal_places=3)
    qty_normal = models.DecimalField(max_digits=14, decimal_places=3)
    qty_max = models.DecimalField(max_digits=14, decimal_places=3)

    class Meta:
        ordering = ["menu_item_id", "variant_id", "stock_item__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["menu_item", "stock_item"],
                condition=Q(variant__isnull=True),
                name="production_line_base_uniq",
            ),
            models.UniqueConstraint(
                fields=["menu_item", "variant", "stock_item"],
                condition=Q(variant__isnull=False),
                name="production_line_size_uniq",
            ),
            models.CheckConstraint(
                condition=Q(qty_min__gt=0)
                & Q(qty_min__lte=F("qty_normal"))
                & Q(qty_normal__lte=F("qty_max")),
                name="production_line_range_ok",
            ),
        ]
        indexes = [models.Index(fields=["tenant", "menu_item"], name="prod_line_t_item")]

    def __str__(self) -> str:
        return f"{self.menu_item_id}/{self.variant_id or 'base'}→{self.stock_item_id}"
