from django.contrib import admin

from .models import Account


@admin.register(Account)
class AccountAdmin(admin.ModelAdmin):
    list_display = ("id", "customer_email", "customer", "product", "start_date", "end_date", "active", "seats_used", "must_reset_password")
    list_select_related = ("customer", "product")
    ordering = ("-id",)  # newest first

    @admin.display(description="E-mail", ordering="customer__email")
    def customer_email(self, obj):
        return obj.customer.email
    list_filter = ("active", "product", "must_reset_password")
    search_fields = ("customer__email", "customer__name", "customer__company")
    date_hierarchy = "end_date"
    raw_id_fields = ("customer",)
