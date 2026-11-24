"""Business logic for creating a web order (kept out of the view so it can be tested and reused)."""
import re
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.utils import timezone

from apps.billing.vat import calculate_vat
from apps.billing.vat_number import normalize
from apps.customers.models import Customer

from apps.imports.textutil import norm_key

from .models import Discount, Order

def apply_discount(price, discount):
    """Price after the percentage of a Discount row (None = no discount). Returns (discounted_price, code, amount, pct)."""
    if discount is None:
        return price, "", Decimal("0.00"), Decimal("0.00")
    factor = (Decimal(100) - discount.percentage) / Decimal(100)
    discounted = (price * factor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    amount = (price - discounted).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return discounted, discount.code, amount, discount.percentage


def quote(product, country, vat_number, is_company, discount=None):
    """Everything the customer sees on the confirmation page, computed with the VAT rules. Returns (vat_result, code, discount_amount, discount_pct)."""
    price, code, disc_amount, disc_pct = apply_discount(product.price_excl, discount)
    return calculate_vat(price, country, normalize(vat_number), is_company=is_company), code, disc_amount, disc_pct


def find_discount_in_text(text, discounts=None):
    """Code of the Discount mentioned in a free-text remark (by its code or one of its aliases), or ''. Used by the import."""
    haystack = " " + norm_key(text) + " "
    for d in discounts if discounts is not None else Discount.objects.all():
        for name in [d.code] + [a for a in d.aliases.split(",")]:
            name = norm_key(name)
            if name and re.search(r"(?<![a-z0-9])" + re.escape(name) + r"(?![a-z0-9])", haystack):
                return d.code
    return ""


@transaction.atomic
def create_pending_order(data):
    """Create (or reuse) the customer and save a pending Order. `data` is the cleaned form data."""
    is_company = data["customer_type"] == "company"
    vat_number = normalize(data.get("vat_number")) if is_company else ""
    result, code, disc_amount, disc_pct = quote(data["product"], data["country"], vat_number, is_company, data.get("discount"))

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

    has_discount = bool(code)
    return Order.objects.create(
        customer=customer, product=data["product"],
        course=data.get("course") if data["product"].code == "single" else None,
        order_date=timezone.localdate(), country=data["country"], price_excl=result.price_excl,
        discount_code=code, discount_amount=disc_amount if has_discount else None,
        discount_percentage=disc_pct,
        discount_status="applied_known" if has_discount else "none",
        vat_rate=result.vat_rate, vat_amount=result.vat_amount, total=result.total, reverse_charge=result.reverse_charge,
        status="pending", source="web", remark="company order" if is_company else "",
    )
