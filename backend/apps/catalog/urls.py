from django.urls import path

from apps.catalog import views

urlpatterns = [
    path("categories/", views.categories, name="catalog-categories"),
    path("items/", views.menu_items, name="catalog-items"),
    path("items/<uuid:item_id>/", views.menu_item_detail, name="catalog-item-detail"),
]
