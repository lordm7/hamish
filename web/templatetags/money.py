"""Template filter for showing money amounts.

    {% load money %}
    {{ amount|money }}   ->  "1,234.50"   or  "−15.00" for negatives

Uses the real minus sign (U+2212), which lines up with the digits in tabular figures.
Wrap the output in an element with class "money" so it stays LTR inside Arabic text.
"""

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django import template

register = template.Library()

MINUS = "−"


@register.filter
def money(value):
    """Format a number as an amount with 2 decimals and thousands separators."""
    if value is None or value == "":
        return ""
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        return value
    text = f"{abs(amount):,.2f}"
    return f"{MINUS}{text}" if amount < 0 else text


@register.filter
def plain_number(value):
    """Show a Decimal without trailing zeros, e.g. an exchange rate 3.750000 -> "3.75".

    Always uses "." and Latin digits (like money), so wrap it in class="money" as well.
    """
    if value is None or value == "":
        return ""
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return value
    # normalize() drops trailing zeros; the "f" format avoids exponents such as "1E+1".
    return f"{number.normalize():f}"
