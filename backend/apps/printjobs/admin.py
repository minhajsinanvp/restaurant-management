from django.contrib import admin

from apps.printjobs.models import PrintAgent, PrintJob


@admin.register(PrintJob)
class PrintJobAdmin(admin.ModelAdmin):
    list_display = ("id", "tenant", "kind", "status", "created_at", "printed_at")
    list_filter = ("kind", "status")
    readonly_fields = ("payload", "created_at", "updated_at")


@admin.register(PrintAgent)
class PrintAgentAdmin(admin.ModelAdmin):
    list_display = (
        "agent_id",
        "tenant",
        "device_label",
        "transport",
        "os_name",
        "printer_status",
        "last_seen",
    )
    list_filter = ("transport", "os_name")
    readonly_fields = ("created_at", "updated_at", "last_seen", "meta")
