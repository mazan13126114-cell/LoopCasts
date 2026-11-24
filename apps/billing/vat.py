"""VAT rules for LoopCasts (a Belgian seller). All money is Decimal."""
import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

EU_COUNTRIES = frozenset(
    "AT BE BG CY CZ DE DK EE ES FI FR GR HR HU IE IT LT LU LV MT NL PL PT RO SE SI SK".split()
)
SELLER_COUNTRY = "BE"
STANDARD_RATE = Decimal("21.00")
CENT = Decimal("0.01")


@dataclass(frozen=True)
class VatResult:
    price_excl: Decimal
    vat_rate: Decimal
    vat_amount: Decimal
    total: Decimal
    reverse_charge: bool


def round_money(value: Decimal) -> Decimal:
    """Round half up to 2 decimals."""
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def has_vat_number(vat_number) -> bool:
    return bool(vat_number and re.sub(r"[\s.\-]", "", str(vat_number)))


def calculate_vat(price_excl, country, vat_number="", is_company=None) -> VatResult:
    """Return VAT for a sale.

    - Belgium: 21 % (also for companies).
    - Other EU country, company with a VAT number: 0 % and reverse charge.
    - Other EU country, private person (or company without VAT number): 21 %.
    - Outside the EU: 0 %.
    `is_company` defaults to "a VAT number was given".
    """
    price = round_money(Decimal(price_excl))
    country = (country or "").strip().upper()
    if is_company is None:
        is_company = has_vat_number(vat_number)

    reverse = False
    if country == SELLER_COUNTRY:
        rate = STANDARD_RATE
    elif country in EU_COUNTRIES:
        if is_company and has_vat_number(vat_number):
            rate, reverse = Decimal("0.00"), True
        else:
            rate = STANDARD_RATE
    else:
        rate = Decimal("0.00")

    vat = round_money(price * rate / Decimal(100))
    return VatResult(price, rate, vat, price + vat, reverse)
