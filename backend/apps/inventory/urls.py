from django.urls import path

from apps.inventory import views

urlpatterns = [
    path("items/", views.stock_items, name="inventory-items"),
    path("items/<uuid:item_id>/adjust/", views.adjust_stock, name="inventory-adjust"),
    path("low-stock/", views.low_stock, name="inventory-low-stock"),
    path("movements/", views.movements, name="inventory-movements"),
    path("waste/", views.waste_logs, name="inventory-waste"),
    path("receives/", views.stock_receives, name="inventory-receives"),
    path(
        "receives/<uuid:receive_id>/",
        views.stock_receive_detail,
        name="inventory-receive-detail",
    ),
    path("suppliers/", views.suppliers, name="inventory-suppliers"),
    path(
        "suppliers/<uuid:supplier_id>/",
        views.supplier_detail,
        name="inventory-supplier-detail",
    ),
    path("transfers/", views.stock_transfers, name="inventory-transfers"),
    path(
        "transfers/<uuid:transfer_id>/",
        views.stock_transfer_detail,
        name="inventory-transfer-detail",
    ),
    path("recipe-components/", views.recipe_components, name="inventory-recipe"),
]
