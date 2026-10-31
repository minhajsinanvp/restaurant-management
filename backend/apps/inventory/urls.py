from django.urls import path

from apps.inventory import views

urlpatterns = [
    path("items/", views.stock_items, name="inventory-items"),
    path("items/<uuid:item_id>/", views.stock_item_detail, name="inventory-item-detail"),
    path("items/<uuid:item_id>/adjust/", views.adjust_stock, name="inventory-adjust"),
    path("low-stock/", views.low_stock, name="inventory-low-stock"),
    path(
        "low-stock/summary/",
        views.low_stock_summary,
        name="inventory-low-stock-summary",
    ),
    path(
        "low-stock/notify/",
        views.low_stock_notify,
        name="inventory-low-stock-notify",
    ),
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
    path("purchase-orders/", views.purchase_orders, name="inventory-purchase-orders"),
    path(
        "purchase-orders/<uuid:po_id>/",
        views.purchase_order_detail,
        name="inventory-purchase-order-detail",
    ),
    path(
        "purchase-orders/<uuid:po_id>/order/",
        views.purchase_order_mark_ordered,
        name="inventory-purchase-order-order",
    ),
    path(
        "purchase-orders/<uuid:po_id>/cancel/",
        views.purchase_order_cancel,
        name="inventory-purchase-order-cancel",
    ),
    path("transfers/", views.stock_transfers, name="inventory-transfers"),
    path(
        "transfers/<uuid:transfer_id>/",
        views.stock_transfer_detail,
        name="inventory-transfer-detail",
    ),
    path("recipe-components/", views.recipe_components, name="inventory-recipe"),
    path(
        "recipes/<uuid:menu_item_id>/",
        views.recipe_detail,
        name="inventory-recipe-detail",
    ),
]
