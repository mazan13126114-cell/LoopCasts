from django.contrib import admin

from .models import Order, Product


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "price_excl", "seats")
    search_fields = ("code", "name")


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("id", "order_date", "customer", "product", "country", "price_excl", "vat_amount", "total", "reverse_charge", "status", "source")
    list_filter = ("status", "source", "product", "country", "reverse_charge")
    search_fields = ("customer__email", "customer__name", "customer__company", "legacy_reference", "remark")
    date_hierarchy = "order_date"
    raw_id_fields = ("customer", "course")
