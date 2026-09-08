from django.contrib import admin

from apps.printjobs.models import PrintJob


@admin.register(PrintJob)
class PrintJobAdmin(admin.ModelAdmin):
    list_display = ("id", "tenant", "kind", "status", "created_at", "printed_at")
    list_filter = ("kind", "status")
    readonly_fields = ("payload", "created_at", "updated_at")
