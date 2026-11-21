"""Money helpers: rounding to halalas and parsing what a seller types.

All money in Hamish is a `Decimal` (never a float: floats cannot represent 0.1 exactly).
SAR has 100 halalas to the riyal, so every amount is rounded to 2 decimals, and
halves round UP (0.005 -> 0.01), which is how people expect money to round.
"""

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

HALALA = Decimal("0.01")
VAT_RATE = Decimal("0.15")  # Saudi VAT (ZATCA): 15%

# Arabic-Indic digits U+0660..U+0669 -> ASCII, plus the Arabic decimal separator
# U+066B and the Arabic thousands separator U+066C.
_ARABIC_DIGITS = {ord("٠") + i: str(i) for i in range(10)}
_NUMBER = re.compile(r"\d+(\.\d+)?")


def q(x: Decimal) -> Decimal:
    """Round to the nearest halala (0.01), halves going up."""
    return x.quantize(HALALA, rounding=ROUND_HALF_UP)


def parse_money(text: str) -> Decimal:
    """Turn user-typed text such as "1,234.50" or "٩٩٫٥" into a Decimal.

    Accepts Western and Arabic-Indic digits, '.' or '٫' as the decimal point, and
    ',' or '٬' as thousands separators (they are simply dropped).
    Raises ValueError for anything that is not a plain non-negative number.
    """
    cleaned = text.strip().translate(_ARABIC_DIGITS)
    cleaned = cleaned.replace("٫", ".").replace("٬", "").replace(",", "")
    if not _NUMBER.fullmatch(cleaned):
        raise ValueError(f"not a valid amount: {text!r}")
    try:
        return Decimal(cleaned)
    except InvalidOperation as exc:  # pragma: no cover - regex already guards this
        raise ValueError(f"not a valid amount: {text!r}") from exc
