"""Catalog models — see docs/v2/types/catalog.md."""
from __future__ import annotations

from django.db import models

from apps.core.models import TenantAwareModel


def category_image_upload_to(instance: "Category", filename: str) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "jpg"
    if ext not in ("jpg", "jpeg", "png", "webp", "gif"):
        ext = "jpg"
    return f"catalog/{instance.tenant_id}/categories/{instance.id}.{ext}"


def menu_item_image_upload_to(instance: "MenuItem", filename: str) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "jpg"
    if ext not in ("jpg", "jpeg", "png", "webp", "gif"):
        ext = "jpg"
    return f"catalog/{instance.tenant_id}/items/{instance.id}.{ext}"


class Category(TenantAwareModel):
    name = models.CharField(max_length=128)
    slug = models.SlugField(max_length=128)
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    image = models.ImageField(
        upload_to=category_image_upload_to,
        blank=True,
        null=True,
        max_length=512,
    )
    # KOT routing: a PrintStation *code*, resolved in the order's branch ("" = the branch's
    # default kitchen station). Code, not FK, so one menu routes in every branch.
    print_station = models.SlugField(max_length=32, blank=True, default="")

    class Meta:
        ordering = ["sort_order", "name"]
        verbose_name_plural = "categories"
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="catalog_category_tenant_slug_uniq"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.tenant.slug}:{self.slug}"


class MenuItem(TenantAwareModel):
    category = models.ForeignKey(
        Category, on_delete=models.PROTECT, related_name="items"
    )
    name = models.CharField(max_length=255)
    slug = models.SlugField(max_length=255)
    description = models.TextField(blank=True, default="")
    base_price = models.DecimalField(max_digits=12, decimal_places=2)
    currency_code = models.CharField(max_length=3, default="INR")
    is_veg = models.BooleanField(null=True, blank=True)
    # SAC/HSN printed on GST invoices; restaurant service = 996331
    hsn_sac_code = models.CharField(max_length=8, blank=True, default="996331")
    tax_profile = models.ForeignKey(
        "core.TaxProfile",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="menu_items",
    )
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)
    image = models.ImageField(
        upload_to=menu_item_image_upload_to,
        blank=True,
        null=True,
        max_length=512,
    )
    # Optional KOT station override ("" = use the category's) — print-jobs.md § Routing.
    print_station = models.SlugField(max_length=32, blank=True, default="")

    class Meta:
        ordering = ["sort_order", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="catalog_menuitem_tenant_slug_uniq"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.tenant.slug}:{self.slug}"


class MenuItemVariant(TenantAwareModel):
    item = models.ForeignKey(
        MenuItem, on_delete=models.CASCADE, related_name="variants"
    )
    name = models.CharField(max_length=64)
    price = models.DecimalField(max_digits=12, decimal_places=2)
    currency_code = models.CharField(max_length=3, default="INR")
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["item", "name"], name="catalog_variant_item_name_uniq"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.item.slug}:{self.name}"
