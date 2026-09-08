from django.urls import path

from apps.inventory import views

urlpatterns = [
    path("items/", views.stock_items, name="inventory-items"),
    path("items/<uuid:item_id>/adjust/", views.adjust_stock, name="inventory-adjust"),
    path("low-stock/", views.low_stock, name="inventory-low-stock"),
    path("movements/", views.movements, name="inventory-movements"),
    path("waste/", views.waste_logs, name="inventory-waste"),
    path("recipe-components/", views.recipe_components, name="inventory-recipe"),
]
