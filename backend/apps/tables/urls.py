from django.urls import path

from apps.tables import views

urlpatterns = [
    path("", views.tables_list, name="tables-list"),
    path("floor/", views.floor, name="tables-floor"),
    path("reservations/", views.reservations, name="tables-reservations"),
    path(
        "reservations/<uuid:reservation_id>/status/",
        views.reservation_status,
        name="tables-reservation-status",
    ),
    path("<uuid:table_id>/status/", views.table_status, name="tables-status"),
    path("<uuid:table_id>/", views.table_detail, name="tables-detail"),
]
