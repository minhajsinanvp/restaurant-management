from django.contrib import admin

from apps.printjobs.models import BranchPrintSettings, PrintAgent, PrintJob, PrintStation


@admin.register(PrintJob)
class PrintJobAdmin(admin.ModelAdmin):
    list_display = ("id", "tenant", "kind", "status", "station", "created_at", "printed_at")
    list_filter = ("kind", "status")
    readonly_fields = ("payload", "created_at", "updated_at", "claimed_at", "claimed_by")


@admin.register(PrintAgent)
class PrintAgentAdmin(admin.ModelAdmin):
    list_display = (
        "agent_id",
        "tenant",
        "device_label",
        "transport",
        "os_name",
        "printer_status",
        "prints_nothing",
        "last_seen",
        "last_poll_at",
    )
    list_filter = ("transport", "os_name", "prints_nothing")
    readonly_fields = ("created_at", "updated_at", "last_seen", "last_poll_at", "meta")


@admin.register(PrintStation)
class PrintStationAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "tenant", "branch", "is_default_kitchen", "is_receipt")
    list_filter = ("is_default_kitchen", "is_receipt")


@admin.register(BranchPrintSettings)
class BranchPrintSettingsAdmin(admin.ModelAdmin):
    list_display = ("tenant", "branch", "cash_drawer_enabled", "drawer_pin", "routing_managed")
