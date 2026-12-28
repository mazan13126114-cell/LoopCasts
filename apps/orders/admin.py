from django.contrib import admin, messages
from django.utils.html import format_html

from apps.accounts.services import set_password_link
from apps.billing.services import InvoiceError, create_invoice, mark_invoice_paid, record_payment

from .models import Discount, Order, Product


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "price_excl", "seats")
    search_fields = ("code", "name")


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("id", "order_date", "customer", "product", "country", "price_excl", "vat_amount", "total", "reverse_charge", "status", "source")
    ordering = ("-id",)  # newest first
    list_filter = ("status", "source", "product", "country", "reverse_charge")
    search_fields = ("customer__email", "customer__name", "customer__company", "legacy_reference", "invoice_nr", "remark")
    date_hierarchy = "order_date"
    raw_id_fields = ("customer", "course")
    actions = ["action_create_invoice", "action_mark_paid"]

    @admin.action(description="Create invoice (next number, PDF with payment reference)")
    def action_create_invoice(self, request, queryset):
        done = 0
        for order in queryset:
            try:
                invoice = create_invoice(order)
            except InvoiceError as exc:
                self.message_user(request, f"Order {order.pk}: {exc}", messages.WARNING)
            else:
                done += 1
                self.message_user(request, f"Order {order.pk}: invoice {invoice.number} created.", messages.SUCCESS)
        if done:
            self.message_user(request, f"{done} invoice(s) created.", messages.SUCCESS)

    @admin.action(description="Mark as paid (activates the account and sends the set-password link)")
    def action_mark_paid(self, request, queryset):
        done = 0
        for order in queryset:
            invoice = order.invoices.filter(status="open").order_by("-issue_date").first()
            if invoice is None:
                self.message_user(request, f"Order {order.pk}: no open invoice. Create the invoice first.", messages.WARNING)
                continue
            try:
                invoice, account = mark_invoice_paid(invoice)
            except InvoiceError as exc:
                self.message_user(request, f"Order {order.pk}: {exc}", messages.WARNING)
            else:
                record_payment(invoice, "manual", f"admin: {request.user.get_username()}")
                done += 1
                # Show the set-password link in the admin so the customer can log in without email.
                customer = order.customer
                customer.refresh_from_db()
                if customer and customer.user_id:
                    link = set_password_link(customer.user)
                    self.message_user(
                        request,
                        format_html(
                            "Account activated for {}. Set-password link (works once): "
                            "<a href=\"{}\" target=\"_blank\">{}</a>",
                            customer.email, link, link,
                        ),
                        messages.SUCCESS,
                    )
        if done:
            self.message_user(request, f"{done} order(s) marked as paid and account(s) activated.", messages.SUCCESS)


@admin.register(Discount)
class DiscountAdmin(admin.ModelAdmin):
    list_display = ("code", "percentage", "valid_from", "valid_to", "active", "aliases", "notes")
    list_filter = ("active",)
    search_fields = ("code", "aliases", "notes")
    filter_horizontal = ("products",)
