from django.contrib import admin

from apps.tables.models import Reservation, Table


@admin.register(Table)
class TableAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "capacity", "status", "tenant", "is_active")
    list_filter = ("status", "is_active")
    search_fields = ("code", "name")


@admin.register(Reservation)
class ReservationAdmin(admin.ModelAdmin):
    list_display = ("guest_name", "party_size", "starts_at", "table", "status", "tenant")
    list_filter = ("status",)
    search_fields = ("guest_name",)
