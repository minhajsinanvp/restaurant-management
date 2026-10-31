"""Catalog models — see docs/v2/types/catalog.md."""
from __future__ import annotations

import re
from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower

from apps.core.models import TenantAwareModel

# Modifier limits — docs/v2/types/modifiers.md § Model
MODIFIER_MAX_SELECT = 20
MODIFIER_MAX_OPTIONS_PER_GROUP = 30
MODIFIER_MAX_GROUPS_PER_ITEM = 10
MODIFIER_NAME_MAX = 64

# Preset kitchen notes — docs/v2/types/kitchen-notes.md § Preset model
KITCHEN_NOTE_TEXT_MAX = 30
KITCHEN_NOTE_MAX_ACTIVE = 40

# Quick-bill search code — quick-bill.md § Short codes and top sellers
SHORT_CODE_MAX = 8
SHORT_CODE_RE = re.compile(r"[A-Z0-9]*")  # fullmatch on the upper-cased code
# Size share of the item's recipe — reporting.md § Item profit
RECIPE_SHARE_MIN = Decimal("0.001")
RECIPE_SHARE_MAX = Decimal("99.999")
# Size short name printed on bills — receipt.md § Bill looks › Size short names
VARIANT_SHORT_NAME_MAX = 6
VARIANT_SHORT_NAME_ERROR = f"Short name can be up to {VARIANT_SHORT_NAME_MAX} characters."
# The shop's own normal cooking minutes — service-speed.md § 2
COOK_MINUTES_MIN = 1
COOK_MINUTES_MAX = 180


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
    # Not available right now (sold out, no stock, not today…): still on the menu, but POS
    # can't add it (item-availability.md).
    # Separate from is_active (= removed). db_default: pre-migration code keeps inserting.
    is_available = models.BooleanField(default=True, db_default=True)
    sort_order = models.PositiveIntegerField(default=0)
    image = models.ImageField(
        upload_to=menu_item_image_upload_to,
        blank=True,
        null=True,
        max_length=512,
    )
    # Optional KOT station override ("" = use the category's) — print-jobs.md § Routing.
    print_station = models.SlugField(max_length=32, blank=True, default="")
    # Per-unit packing charge on parcel bills (packing-charge.md), ≥ 0; snapshotted onto the
    # invoice line when billed. db_default: pre-migration code keeps inserting.
    packing_charge = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0"), db_default=Decimal("0")
    )
    # Quick-bill search code ("12", "KM"): A–Z / 0–9, stored upper case, "" = none; unique per
    # shop when set. Released ("") when the item is removed (is_active false).
    short_code = models.CharField(
        max_length=SHORT_CODE_MAX, blank=True, default="", db_default=""
    )
    # Service speed (service-speed.md § 2). ``cooking_time`` false = no cooking (drinks, ready
    # snacks, packaged): left out of kitchen time and never makes a KDS ticket late.
    # ``cook_minutes`` = the shop's own normal minutes (1–180), used until enough sales are
    # learned. db_default: pre-migration code keeps inserting during a rolling deploy.
    cooking_time = models.BooleanField(default=True, db_default=True)
    cook_minutes = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(COOK_MINUTES_MIN), MaxValueValidator(COOK_MINUTES_MAX)],
    )

    class Meta:
        ordering = ["sort_order", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="catalog_menuitem_tenant_slug_uniq"
            ),
            models.UniqueConstraint(
                fields=["tenant", "short_code"],
                condition=~Q(short_code=""),
                name="catalog_menuitem_tenant_short_code_uniq",
            ),
            models.CheckConstraint(
                condition=Q(cook_minutes__isnull=True)
                | (Q(cook_minutes__gte=COOK_MINUTES_MIN) & Q(cook_minutes__lte=COOK_MINUTES_MAX)),
                name="catalog_menuitem_cook_minutes_range",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.tenant.slug}:{self.slug}"


class MenuItemPromotion(TenantAwareModel):
    """One "Promote" run of a dish (promote-item.md): waiters see it marked until the shop's
    next day end or until the manager stops it. On now = ``stopped_at`` null and ``ends_at`` in
    the future; past rows stay for Reports."""

    class EndReason(models.TextChoices):
        NONE = "", "On"
        STOPPED = "stopped", "Stopped"
        DAY_END = "day_end", "Day end"
        REMOVED = "removed", "Item removed"

    menu_item = models.ForeignKey(
        MenuItem, on_delete=models.CASCADE, related_name="promotions"
    )
    started_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    stopped_at = models.DateTimeField(null=True, blank=True)
    end_reason = models.CharField(
        max_length=16, choices=EndReason.choices, blank=True, default=EndReason.NONE
    )
    started_by = models.ForeignKey(
        "core.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    stopped_by = models.ForeignKey(
        "core.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["-started_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["menu_item"],
                condition=Q(stopped_at__isnull=True),
                name="catalog_promotion_one_open_per_item",
            ),
        ]
        indexes = [
            # Open rows (POS list, day-end task) and the report's overlap scan.
            models.Index(fields=["tenant", "stopped_at", "ends_at"], name="cat_promo_t_stop_ends"),
            models.Index(fields=["tenant", "started_at"], name="cat_promo_t_started"),
        ]

    def __str__(self) -> str:
        return f"{self.menu_item_id}@{self.started_at:%Y-%m-%d %H:%M}"


class MenuItemVariant(TenantAwareModel):
    item = models.ForeignKey(
        MenuItem, on_delete=models.CASCADE, related_name="variants"
    )
    name = models.CharField(max_length=64)
    # Bills only (receipt.md § Bill looks › Size short names): "Chicken Biriyani (H)". Blank →
    # the first letter of ``name``. KOTs keep the full name. db_default for rolling deploys.
    short_name = models.CharField(
        max_length=VARIANT_SHORT_NAME_MAX, blank=True, default="", db_default=""
    )
    price = models.DecimalField(max_digits=12, decimal_places=2)
    currency_code = models.CharField(max_length=3, default="INR")
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)
    # Part of the item's recipe one unit of this size uses (Quarter 0.25, Full 1): stock
    # deduction and item profit cost = qty_per_sale × recipe_share × qty. db_default: rows
    # inserted by pre-migration code keep today's full-recipe behaviour.
    recipe_share = models.DecimalField(
        max_digits=6, decimal_places=3, default=Decimal("1"), db_default=Decimal("1")
    )

    class Meta:
        ordering = ["sort_order", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["item", "name"], name="catalog_variant_item_name_uniq"
            ),
            models.CheckConstraint(
                condition=Q(recipe_share__gte=RECIPE_SHARE_MIN)
                & Q(recipe_share__lte=RECIPE_SHARE_MAX),
                name="catalog_variant_recipe_share_range",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.item.slug}:{self.name}"


class ModifierGroup(TenantAwareModel):
    """Reusable set of choices ("Spice level", "Add-ons") — modifiers.md."""

    name = models.CharField(max_length=MODIFIER_NAME_MAX)
    min_select = models.PositiveSmallIntegerField(default=0)  # 0 = optional
    max_select = models.PositiveSmallIntegerField(default=1)  # 1 = single choice
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "name"]
        constraints = [
            # Case-insensitive per tenant; soft-deleted rows keep the name (re-add reactivates).
            models.UniqueConstraint(
                F("tenant"), Lower("name"), name="catalog_modgroup_tenant_name_ci_uniq"
            ),
            models.CheckConstraint(
                condition=Q(max_select__gte=1)
                & Q(max_select__lte=MODIFIER_MAX_SELECT)
                & Q(min_select__lte=F("max_select")),
                name="catalog_modgroup_select_range",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.tenant_id}:{self.name}"


class ModifierOption(TenantAwareModel):
    group = models.ForeignKey(
        ModifierGroup, on_delete=models.CASCADE, related_name="options"
    )
    name = models.CharField(max_length=MODIFIER_NAME_MAX)
    price = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "name"]
        constraints = [
            models.UniqueConstraint(
                F("group"), Lower("name"), name="catalog_modoption_group_name_ci_uniq"
            ),
            models.CheckConstraint(
                condition=Q(price__gte=0), name="catalog_modoption_price_gte_0"
            ),
        ]

    def __str__(self) -> str:
        return self.name


class MenuItemModifierGroup(TenantAwareModel):
    """Item opts in to a group; ``sort_order`` = display order on that item."""

    item = models.ForeignKey(
        MenuItem, on_delete=models.CASCADE, related_name="modifier_group_links"
    )
    group = models.ForeignKey(
        ModifierGroup, on_delete=models.CASCADE, related_name="item_links"
    )
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order"]
        constraints = [
            models.UniqueConstraint(
                fields=["item", "group"], name="catalog_item_modgroup_uniq"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.item_id}:{self.group_id}"


class KitchenNote(TenantAwareModel):
    """Preset kitchen note ("Less spicy", "No ice") — kitchen-notes.md. Free text the POS
    taps into ``OrderLine.kitchen_note``; never priced (modifiers are the priced choices)."""

    text = models.CharField(max_length=KITCHEN_NOTE_TEXT_MAX)
    # No rows = offered on every item; else only on items of these categories.
    categories = models.ManyToManyField(
        Category, through="KitchenNoteCategory", related_name="kitchen_notes", blank=True
    )
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["sort_order", "text"]
        constraints = [
            # Case-insensitive per tenant; soft-deleted rows keep the text (re-add reactivates).
            models.UniqueConstraint(
                F("tenant"), Lower("text"), name="catalog_kitchennote_tenant_text_ci_uniq"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.tenant_id}:{self.text}"


class KitchenNoteCategory(TenantAwareModel):
    """Category scope of a preset (tenant-scoped through row, like item ↔ modifier group)."""

    note = models.ForeignKey(
        KitchenNote, on_delete=models.CASCADE, related_name="category_links"
    )
    category = models.ForeignKey(
        Category, on_delete=models.CASCADE, related_name="kitchen_note_links"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["note", "category"], name="catalog_kitchennote_category_uniq"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.note_id}:{self.category_id}"
