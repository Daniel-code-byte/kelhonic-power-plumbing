"""
Money arithmetic shared by quotations and invoices.

All values are Decimal, rounded half-up to 2 places at each stored step.
Currencies are never mixed or converted.
"""
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

ZERO = Decimal("0.00")
CENT = Decimal("0.01")


def q2(value) -> Decimal:
    return Decimal(value or 0).quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Totals:
    subtotal: Decimal
    discount: Decimal
    taxable: Decimal
    tax_amount: Decimal
    grand_total: Decimal


def line_total(quantity, unit_price) -> Decimal:
    return q2(Decimal(quantity or 0) * Decimal(unit_price or 0))


def calculate_totals(lines, discount=ZERO, tax_rate=ZERO) -> Totals:
    """
    lines: iterable of (quantity, unit_price).
    Discount is a fixed amount applied before tax and capped at the subtotal.
    Tax rate is a percentage taken from the country configuration.
    """
    subtotal = q2(sum((line_total(q, p) for q, p in lines), ZERO))
    discount = min(q2(discount), subtotal)
    if discount < ZERO:
        raise ValueError("Discount cannot be negative.")
    rate = Decimal(tax_rate or 0)
    if not ZERO <= rate <= Decimal("100"):
        raise ValueError("Tax rate must be between 0 and 100.")
    taxable = subtotal - discount
    tax_amount = q2(taxable * rate / Decimal("100"))
    return Totals(subtotal, discount, taxable, tax_amount, q2(taxable + tax_amount))


def format_money(amount, currency) -> str:
    """'KSh 1,250.00' / '₦ 1,250.00'. `currency` is a CurrencyConfiguration."""
    symbol = getattr(currency, "symbol", "") or getattr(currency, "code", "")
    return f"{symbol} {q2(amount):,.2f}"


_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
         "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_SCALES = [(10 ** 12, "trillion"), (10 ** 9, "billion"), (10 ** 6, "million"), (1000, "thousand")]
CURRENCY_WORDS = {"KES": ("Kenya Shillings", "cents"), "NGN": ("Naira", "kobo")}


def _words(n: int) -> str:
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("-" + _ONES[n % 10] if n % 10 else "")
    if n < 1000:
        return _ONES[n // 100] + " hundred" + (" and " + _words(n % 100) if n % 100 else "")
    for value, name in _SCALES:
        if n >= value:
            rest = n % value
            sep = " and " if 0 < rest < 100 else (", " if rest else "")
            return _words(n // value) + " " + name + (sep + _words(rest) if rest else "")
    return str(n)


def amount_in_words(amount, currency_code) -> str:
    """'Kenya Shillings one thousand two hundred and fifty, and fifty cents only'."""
    amount = q2(amount)
    whole, cents = int(amount), int((amount - int(amount)) * 100)
    unit, sub = CURRENCY_WORDS.get(currency_code, (currency_code, "cents"))
    text = f"{unit} {_words(whole)}"
    if cents:
        text += f", and {_words(cents)} {sub}"
    text += " only"
    return text[0].upper() + text[1:]
