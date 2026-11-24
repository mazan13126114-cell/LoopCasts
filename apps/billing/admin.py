from django.contrib import admin

from .models import Invoice, InvoiceCounter, Payment


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ("number", "issue_date", "customer_name_snapshot", "amount_excl", "vat", "total", "status", "paid_date")
    list_filter = ("status", "legacy_sheet", "issue_date")
    search_fields = ("number", "customer_name_snapshot")
    date_hierarchy = "issue_date"
    raw_id_fields = ("order", "customer")


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("booking_date", "amount", "counterparty_name", "matched_invoice", "match_method")
    list_filter = ("match_method", "booking_date")
    search_fields = ("counterparty_name", "message", "matched_invoice__number")
    date_hierarchy = "booking_date"
    raw_id_fields = ("matched_invoice",)


@admin.register(InvoiceCounter)
class InvoiceCounterAdmin(admin.ModelAdmin):
    list_display = ("year", "last_number")
