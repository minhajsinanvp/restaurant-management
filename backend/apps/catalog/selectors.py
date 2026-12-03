"""Read helpers for catalog."""
from __future__ import annotations

from uuid import UUID

from django.db.models import Prefetch

from apps.catalog.models import (
    Category,
    KitchenNote,
    KitchenNoteCategory,
    MenuItem,
    MenuItemModifierGroup,
    MenuItemVariant,
    ModifierGroup,
    ModifierOption,
)
from apps.catalog.promotion_services import open_promotions_prefetch
from apps.core.models import Tenant


def list_categories(tenant: Tenant, *, active_only: bool = True):
    qs = Category.objects.for_tenant(tenant)
    if active_only:
        qs = qs.filter(is_active=True)
    return qs


def _active_variants_prefetch():
    return Prefetch(
        "variants",
        queryset=MenuItemVariant.objects.filter(is_active=True).order_by(
            "sort_order", "name"
        ),
    )


def _item_modifier_links_prefetch():
    """Every group link of the item (link order, incl. inactive groups) with the group's
    active options as ``group.active_options``. Feeds both ``modifier_group_ids`` (all links)
    and ``modifier_groups`` (active, non-empty) in 2 queries total, not per item."""
    return Prefetch(
        "modifier_group_links",
        queryset=MenuItemModifierGroup.objects.select_related("group")
        .prefetch_related(
            Prefetch(
                "group__options",
                queryset=ModifierOption.objects.filter(is_active=True).order_by(
                    "sort_order", "name"
                ),
                to_attr="active_options",
            )
        )
        .order_by("sort_order", "created_at"),
        to_attr="all_modifier_links",
    )


def list_menu_items(
    tenant: Tenant,
    *,
    category_id: UUID | str | None = None,
    active_only: bool = True,
):
    qs = (
        MenuItem.objects.for_tenant(tenant)
        # tax_profile: the list's GST % and profile id without a query per dish.
        .select_related("category", "tax_profile")
        .prefetch_related(
            _active_variants_prefetch(), _item_modifier_links_prefetch(), open_promotions_prefetch()
        )
    )
    if active_only:
        qs = qs.filter(is_active=True)
    if category_id:
        qs = qs.filter(category_id=category_id)
    return qs


def get_category(tenant: Tenant, category_id: UUID) -> Category | None:
    return Category.objects.for_tenant(tenant).filter(pk=category_id).first()


def get_menu_item(tenant: Tenant, item_id: UUID) -> MenuItem | None:
    return (
        MenuItem.objects.for_tenant(tenant)
        .select_related("category")
        .prefetch_related(
            _active_variants_prefetch(), _item_modifier_links_prefetch(), open_promotions_prefetch()
        )
        .filter(pk=item_id)
        .first()
    )


def get_variant(tenant: Tenant, variant_id: UUID) -> MenuItemVariant | None:
    return (
        MenuItemVariant.objects.for_tenant(tenant)
        .select_related("item")
        .filter(pk=variant_id)
        .first()
    )


def list_modifier_groups(tenant: Tenant, *, include_inactive: bool = False):
    """Groups with options (``group.listed_options``); active only unless ``include_inactive``."""
    options = ModifierOption.objects.order_by("sort_order", "name")
    qs = ModifierGroup.objects.for_tenant(tenant)
    if not include_inactive:
        qs = qs.filter(is_active=True)
        options = options.filter(is_active=True)
    return qs.prefetch_related(
        Prefetch("options", queryset=options, to_attr="listed_options")
    ).order_by("sort_order", "name")


def get_modifier_group(
    tenant: Tenant, group_id: UUID, *, include_inactive_options: bool = False
) -> ModifierGroup | None:
    options = ModifierOption.objects.order_by("sort_order", "name")
    if not include_inactive_options:
        options = options.filter(is_active=True)
    return (
        ModifierGroup.objects.for_tenant(tenant)
        .prefetch_related(Prefetch("options", queryset=options, to_attr="listed_options"))
        .filter(pk=group_id)
        .first()
    )


def get_modifier_option(tenant: Tenant, option_id: UUID) -> ModifierOption | None:
    return (
        ModifierOption.objects.for_tenant(tenant)
        .select_related("group")
        .filter(pk=option_id)
        .first()
    )


# --- preset kitchen notes (kitchen-notes.md) -------------------------------------------


def _note_category_links_prefetch():
    """Category links in category display order as ``note.listed_category_links``."""
    return Prefetch(
        "category_links",
        queryset=KitchenNoteCategory.objects.order_by(
            "category__sort_order", "category__name", "category_id"
        ),
        to_attr="listed_category_links",
    )


def list_kitchen_notes(tenant: Tenant, *, include_inactive: bool = False):
    """Active presets (sort_order, then text); every preset with ``include_inactive``."""
    qs = KitchenNote.objects.for_tenant(tenant)
    if not include_inactive:
        qs = qs.filter(is_active=True)
    return qs.prefetch_related(_note_category_links_prefetch()).order_by(
        "sort_order", "text", "id"
    )


def get_kitchen_note(tenant: Tenant, note_id: UUID) -> KitchenNote | None:
    return (
        KitchenNote.objects.for_tenant(tenant)
        .prefetch_related(_note_category_links_prefetch())
        .filter(pk=note_id)
        .first()
    )
