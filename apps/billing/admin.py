from django.contrib import admin
from django.utils.html import format_html

from .models import Invoice, InvoiceCounter, Payment, Reminder


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ("number", "issue_date", "customer_name_snapshot", "amount_excl", "vat", "total", "status", "paid_date")
    ordering = ("-id",)  # newest first
    list_filter = ("status", "reminders_on_hold", "legacy_sheet", "issue_date")
    search_fields = ("number", "customer_name_snapshot")
    date_hierarchy = "issue_date"
    raw_id_fields = ("order", "customer")
    readonly_fields = ("download_pdf_link",)

    @admin.display(description="PDF")
    def download_pdf_link(self, obj):
        if obj.pdf:
            return format_html('<a href="{}" target="_blank">⬇ Download PDF</a>', obj.pdf.url)
        return "No PDF yet"


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("booking_date", "amount", "counterparty_name", "matched_invoice", "match_method", "imported_from")
    ordering = ("-id",)  # newest first
    list_filter = ("match_method", "booking_date")
    search_fields = ("counterparty_name", "message", "matched_invoice__number")
    date_hierarchy = "booking_date"
    raw_id_fields = ("matched_invoice",)


@admin.register(InvoiceCounter)
class InvoiceCounterAdmin(admin.ModelAdmin):
    list_display = ("year", "last_number")


@admin.register(Reminder)
class ReminderAdmin(admin.ModelAdmin):
    list_display = ("sent_on", "kind", "number", "invoice", "account", "test_mode")
    list_filter = ("kind", "test_mode", "sent_on")
    raw_id_fields = ("invoice", "account")
