from django.urls import path

from apps.catalog import views

urlpatterns = [
    path("categories/", views.categories, name="catalog-categories"),
    path(
        "categories/<uuid:category_id>/",
        views.category_detail,
        name="catalog-category-detail",
    ),
    path(
        "categories/<uuid:category_id>/image/",
        views.category_image,
        name="catalog-category-image",
    ),
    path("items/", views.menu_items, name="catalog-items"),
    # Bulk available / not available — docs/v2/types/item-availability.md
    path(
        "items/availability/",
        views.menu_items_availability,
        name="catalog-items-availability",
    ),
    # Top sellers for Quick bill — docs/v2/types/quick-bill.md § Short codes and top sellers
    path("items/top/", views.menu_items_top, name="catalog-items-top"),
    # Promote an item — docs/v2/types/promote-item.md
    path("items/promoted/", views.menu_items_promoted, name="catalog-items-promoted"),
    # Cook times sheet — docs/v2/types/service-speed.md § 2
    path(
        "items/cook-times.xlsx",
        views.menu_items_cook_times_sheet,
        name="catalog-items-cook-times-sheet",
    ),
    path(
        "items/cook-times/",
        views.menu_items_cook_times_import,
        name="catalog-items-cook-times-import",
    ),
    path("items/<uuid:item_id>/", views.menu_item_detail, name="catalog-item-detail"),
    path(
        "items/<uuid:item_id>/promote/",
        views.menu_item_promote,
        name="catalog-item-promote",
    ),
    path(
        "items/<uuid:item_id>/image/",
        views.menu_item_image,
        name="catalog-item-image",
    ),
    path(
        "items/<uuid:item_id>/variants/",
        views.item_variants,
        name="catalog-item-variants",
    ),
    path(
        "variants/<uuid:variant_id>/",
        views.variant_detail,
        name="catalog-variant-detail",
    ),
    # Modifiers / add-ons — docs/v2/types/modifiers.md
    path(
        "items/<uuid:item_id>/modifier-groups/",
        views.item_modifier_groups,
        name="catalog-item-modifier-groups",
    ),
    path("modifier-groups/", views.modifier_groups, name="catalog-modifier-groups"),
    path(
        "modifier-groups/<uuid:group_id>/",
        views.modifier_group_detail,
        name="catalog-modifier-group-detail",
    ),
    path(
        "modifier-groups/<uuid:group_id>/options/",
        views.modifier_group_options,
        name="catalog-modifier-group-options",
    ),
    path(
        "modifier-options/<uuid:option_id>/",
        views.modifier_option_detail,
        name="catalog-modifier-option-detail",
    ),
    # Preset kitchen notes — docs/v2/types/kitchen-notes.md
    path("kitchen-notes/", views.kitchen_notes, name="catalog-kitchen-notes"),
    path(
        "kitchen-notes/<uuid:note_id>/",
        views.kitchen_note_detail,
        name="catalog-kitchen-note-detail",
    ),
]
