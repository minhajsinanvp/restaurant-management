import uuid

from django.db import models

from apps.tenants.models import TenantOwnedModel


class Category(TenantOwnedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=128)
    sort_order = models.IntegerField(default=0)
    station = models.ForeignKey(
        "printing.KitchenStation",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="categories",
        help_text="Default kitchen station for items in this category.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "categories"
        ordering = ["sort_order", "name"]

    def __str__(self):
        return self.name


class MenuItem(TenantOwnedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    category = models.ForeignKey(Category, on_delete=models.CASCADE, related_name="items")
    name = models.CharField(max_length=128)
    description = models.TextField(blank=True, null=True)
    price = models.IntegerField(help_text="Full plate price (₹)")
    price_half = models.IntegerField(
        null=True,
        blank=True,
        help_text="Half plate price (₹). Leave blank if not offered.",
    )
    price_three_quarter = models.IntegerField(
        null=True,
        blank=True,
        help_text="Three-quarter plate price (₹). Leave blank if not offered.",
    )
    price_quarter = models.IntegerField(
        null=True,
        blank=True,
        help_text="Quarter plate price (₹). Leave blank if not offered.",
    )
    image_url = models.URLField(blank=True, null=True)
    is_veg = models.BooleanField(default=True)
    available = models.BooleanField(
        default=True,
        help_text="Day-to-day 86 / available for ordering (separate from soft-delete is_active)",
    )
    is_favourite = models.BooleanField(
        default=False,
        help_text="Starred / special item shown in staff Favourites tab",
    )
    station = models.ForeignKey(
        "printing.KitchenStation",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="menu_items",
        help_text="Overrides category station when set.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-is_favourite", "category__sort_order", "name"]

    def __str__(self):
        return self.name
