from django.urls import path

from apps.orders import views

urlpatterns = [
    path("", views.orders, name="orders-list"),
    path("kds/", views.kds, name="orders-kds"),
    # Before the <uuid:order_id>/ routes (quick-bill.md).
    path("quick-sale/", views.quick_sale, name="orders-quick-sale"),
    path("open/", views.open_orders, name="orders-open"),
    path("totals/", views.order_totals, name="orders-totals"),  # quick-bill.md § Bill preview
    path("rings/", views.rings, name="orders-rings"),  # waiter-rings.md § 5
    path("<uuid:order_id>/", views.order_detail, name="orders-detail"),
    path("<uuid:order_id>/lines/", views.add_line, name="orders-add-line"),
    path("<uuid:order_id>/send-kitchen/", views.send_kitchen, name="orders-send-kitchen"),
    path("<uuid:order_id>/cancel/", views.cancel, name="orders-cancel"),
    path("<uuid:order_id>/drop-empty/", views.drop_empty, name="orders-drop-empty"),
    path("<uuid:order_id>/bill/", views.bill_order, name="orders-bill"),
    path("<uuid:order_id>/move-table/", views.move_table, name="orders-move-table"),
    path("<uuid:order_id>/merge/", views.merge, name="orders-merge"),
    path("<uuid:order_id>/move-lines/", views.move_lines, name="orders-move-lines"),
    path("<uuid:order_id>/parcel/", views.parcel, name="orders-parcel"),
    path("<uuid:order_id>/contact/", views.contact, name="orders-contact"),
    path("<uuid:order_id>/served/", views.served, name="orders-served"),
    path("<uuid:order_id>/ring/", views.ring, name="orders-ring"),
    path("<uuid:order_id>/quick-add/", views.quick_add, name="orders-quick-add"),
    path("<uuid:order_id>/quick-remove/", views.quick_remove, name="orders-quick-remove"),
    path("<uuid:order_id>/cancel-items/", views.cancel_items, name="orders-cancel-items"),
    path("<uuid:order_id>/quick-edit/", views.quick_edit, name="orders-quick-edit"),
    path("<uuid:order_id>/checkout/", views.checkout, name="orders-checkout"),
    path("<uuid:order_id>/bill-preview/", views.bill_preview, name="orders-bill-preview"),
    path("lines/<uuid:line_id>/status/", views.line_status, name="orders-line-status"),
    path("lines/<uuid:line_id>/void/", views.line_void, name="orders-line-void"),
    path("lines/<uuid:line_id>/seat/", views.line_seat, name="orders-line-seat"),
    path("lines/<uuid:line_id>/note/", views.line_note, name="orders-line-note"),
    path("lines/<uuid:line_id>/discount/", views.line_discount, name="orders-line-discount"),
    path(
        "lines/<uuid:line_id>/quantity/",
        views.line_quantity,
        name="orders-line-quantity",
    ),
]
