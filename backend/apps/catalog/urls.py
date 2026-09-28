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
    path("items/<uuid:item_id>/", views.menu_item_detail, name="catalog-item-detail"),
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
]
