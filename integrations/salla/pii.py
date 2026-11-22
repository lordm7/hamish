"""The privacy gate between Salla and our database (PDPL).

Salla's order JSON is full of end-customer data: name, mobile, email, address. We must
never store or log it. `strip_order` is a WHITELIST: it copies the few fields we need
and nothing else, so a new customer field Salla adds tomorrow is dropped by default.
Every order passes through here before any other code touches it.
"""

from decimal import Decimal, InvalidOperation

ZERO = Decimal("0")


def _amount(value) -> Decimal:
    """Salla sends money as a number or as {"amount": 12.5, "currency": "SAR"}."""
    if isinstance(value, dict):
        value = value.get("amount")
    try:
        return Decimal(str(value)) if value not in (None, "") else ZERO
    except InvalidOperation:
        return ZERO


def _day(value) -> str:
    """'YYYY-MM-DD' from Salla's {"date": "2026-11-01 10:00:00.000000", ...} or a string."""
    if isinstance(value, dict):
        value = value.get("date")
    return str(value or "")[:10]


def _slug(value) -> str:
    """Salla's status is {"id", "name", "slug"}; only the slug is kept."""
    if isinstance(value, dict):
        value = value.get("slug")
    return str(value or "").strip().lower()


def _item(item: dict) -> dict:
    amounts = item.get("amounts") or {}
    product = item.get("product") if isinstance(item.get("product"), dict) else {}
    product_id = item.get("product_id") or product.get("id")
    return {
        "id": str(item.get("id", "")),
        "product_id": str(product_id) if product_id not in (None, "") else "",
        "sku": str(item.get("sku") or product.get("sku") or "")[:64],
        "quantity": int(item.get("quantity") or 0),
        # Per-unit price WITHOUT tax, and the line's total discount without tax.
        "price_ex_tax": str(_amount(amounts.get("price_without_tax"))),
        "discount": str(_amount(amounts.get("total_discount"))),
    }


def strip_order(order: dict) -> dict:
    """Copy only: id, date, status slug, items and the cash-on-delivery fee."""
    amounts = order.get("amounts") or {}
    return {
        "id": str(order.get("id", "")),
        "date": _day(order.get("date")),
        "status": _slug(order.get("status")),
        "items": [_item(i) for i in order.get("items") or [] if isinstance(i, dict)],
        "cod_fee": str(_amount(amounts.get("cod_cost"))),
    }
