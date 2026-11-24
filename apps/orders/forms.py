from django import forms

from apps.billing.vat import EU_COUNTRIES
from apps.billing.vat_number import check_vat_format
from apps.courses.models import Course

from django.utils import timezone

from .models import Discount, Product

COUNTRIES = [
    ("BE", "Belgium"), ("NL", "Netherlands"), ("FR", "France"), ("DE", "Germany"), ("LU", "Luxembourg"), ("AT", "Austria"),
    ("BG", "Bulgaria"), ("CY", "Cyprus"), ("CZ", "Czechia"), ("DK", "Denmark"), ("EE", "Estonia"), ("ES", "Spain"),
    ("FI", "Finland"), ("GR", "Greece"), ("HR", "Croatia"), ("HU", "Hungary"), ("IE", "Ireland"), ("IT", "Italy"),
    ("LT", "Lithuania"), ("LV", "Latvia"), ("MT", "Malta"), ("PL", "Poland"), ("PT", "Portugal"), ("RO", "Romania"),
    ("SE", "Sweden"), ("SI", "Slovenia"), ("SK", "Slovakia"),
    ("GB", "United Kingdom"), ("CH", "Switzerland"), ("NO", "Norway"), ("US", "United States"), ("CA", "Canada"),
    ("AU", "Australia"), ("IN", "India"), ("BR", "Brazil"),
]


class OrderForm(forms.Form):
    name = forms.CharField(max_length=200, label="Full name")
    email = forms.EmailField(max_length=254, label="E-mail")
    product = forms.ModelChoiceField(queryset=Product.objects.all(), empty_label="Choose a product", label="Product")
    course = forms.ModelChoiceField(
        queryset=Course.objects.filter(status="live"), required=False, empty_label="Choose a course",
        label="Course (single course only)",
    )
    customer_type = forms.ChoiceField(
        choices=[("private", "Private person"), ("company", "Company")], initial="private",
        widget=forms.RadioSelect, label="I order as",
    )
    company = forms.CharField(max_length=200, required=False, label="Company name")
    address = forms.CharField(max_length=500, widget=forms.Textarea(attrs={"rows": 3}), label="Address")
    country = forms.ChoiceField(choices=[("", "Choose a country")] + COUNTRIES, label="Country")
    vat_number = forms.CharField(max_length=32, required=False, label="VAT number (companies)")
    discount_code = forms.CharField(max_length=50, required=False, label="Discount code")

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()

    def clean_discount_code(self):
        return self.cleaned_data["discount_code"].strip().upper()

    def clean(self):
        data = super().clean()
        product, ctype, country = data.get("product"), data.get("customer_type"), data.get("country")
        data["discount"] = None
        code = data.get("discount_code")
        if code and product:
            discount = Discount.objects.filter(code=code).first()
            ok, reason = discount.can_use(product, timezone.localdate()) if discount else (False, "This discount code is not valid.")
            if ok:
                data["discount"] = discount
            else:
                self.add_error("discount_code", reason)
        if product and product.code == "single" and not data.get("course"):
            self.add_error("course", "Please choose the course you want to buy.")
        if ctype == "company":
            if not data.get("company"):
                self.add_error("company", "Please enter the company name.")
            vat = data.get("vat_number")
            # A company without VAT number is allowed, but then it pays VAT (no reverse charge).
            if vat and country in EU_COUNTRIES:
                ok, message = check_vat_format(country, vat)
                if not ok:
                    self.add_error("vat_number", message)
                # TODO(VIES): billing.vat_number.vies_check() would confirm that the number really exists.
        return data
