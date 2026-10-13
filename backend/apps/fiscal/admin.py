from django.contrib import admin

from apps.fiscal.models import CreditNote, CreditNoteLine, DocumentSequence


@admin.register(DocumentSequence)
class DocumentSequenceAdmin(admin.ModelAdmin):
    list_display = ("tenant", "doc_kind", "series", "financial_year", "next_value", "branch")
    list_filter = ("doc_kind", "financial_year")
    readonly_fields = ("next_value",)


class CreditNoteLineInline(admin.TabularInline):
    model = CreditNoteLine
    extra = 0
    can_delete = False
    readonly_fields = [f.name for f in CreditNoteLine._meta.fields]


@admin.register(CreditNote)
class CreditNoteAdmin(admin.ModelAdmin):
    list_display = ("number", "original_invoice_number", "total", "refund_method", "tenant", "issued_at")
    search_fields = ("number", "original_invoice_number")
    inlines = [CreditNoteLineInline]

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
