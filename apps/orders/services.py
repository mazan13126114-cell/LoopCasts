"""Business logic for creating a web order (kept out of the view so it can be tested and reused)."""
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.billing.vat import calculate_vat
from apps.billing.vat_number import normalize
from apps.customers.models import Customer

from .models import Order

# Discount codes the company uses: fraction taken off the price excl. VAT.
# Assumption: BLACKFRIDAY = 30 % (the order remarks say "BF -30%").
DISCOUNT_CODES = {"BLACKFRIDAY": Decimal("0.30")}


def apply_discount(price, code):
    """Return (price after discount, normalised code). Unknown codes are rejected by the form before this."""
    code = (code or "").strip().upper()
    if not code:
        return price, ""
    return (price * (Decimal(1) - DISCOUNT_CODES[code])).quantize(Decimal("0.01")), code


def quote(product, country, vat_number, is_company, discount_code=""):
    """Everything the customer sees on the confirmation page, computed with the VAT rules."""
    price, code = apply_discount(product.price_excl, discount_code)
    return calculate_vat(price, country, normalize(vat_number), is_company=is_company), code


@transaction.atomic
def create_pending_order(data):
    """Create (or reuse) the customer and save a pending Order. `data` is the cleaned form data."""
    is_company = data["customer_type"] == "company"
    vat_number = normalize(data.get("vat_number")) if is_company else ""
    result, code = quote(data["product"], data["country"], vat_number, is_company, data.get("discount_code"))

    customer, created = Customer.objects.get_or_create(email=data["email"])
    updates = {
        "name": data["name"], "company": data.get("company", "") if is_company else "",
        "vat_number": vat_number, "country": data["country"], "address": data["address"],
    }
    for field, value in updates.items():
        # Never overwrite an existing customer's details from an unauthenticated form: only fill blanks.
        if created or not getattr(customer, field):
            setattr(customer, field, value)
    customer.save()

    return Order.objects.create(
        customer=customer, product=data["product"],
        course=data.get("course") if data["product"].code == "single" else None,
        order_date=timezone.localdate(), country=data["country"], price_excl=result.price_excl, discount_code=code,
        vat_rate=result.vat_rate, vat_amount=result.vat_amount, total=result.total, reverse_charge=result.reverse_charge,
        status="pending", source="web", remark="company order" if is_company else "",
    )
