"""Salla product sync (read-only). Orders are added by Task 8.

Each Salla product becomes a Hamish Product (matched on account + source "salla" +
external_id, so running the sync again never duplicates) with one Listing on the Salla
channel. Salla's `cost_price` is only a SUGGESTION on the product: it becomes a real
ProductCost only when the seller confirms it. Later syncs refresh just the name, SKU,
barcode, Salla price and the suggestion; everything the seller edited stays.
"""

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from catalog.models import Channel, Listing, Product
from integrations.salla.client import SallaClient
from pricing.money import q

VAT_RATE = Decimal("1.15")
ARABIC_LETTERS = re.compile(r"[؀-ۿ]")
GRAMS_PER_UNIT = {"kg": Decimal("1000"), "g": Decimal("1"),
                  "lb": Decimal("453.592"), "oz": Decimal("28.3495")}


@dataclass
class SyncResult:
    created: int = 0
    updated: int = 0
    skipped: int = 0


def _amount(value) -> Decimal | None:
    """Salla sends money as a number or as {"amount": 12.5, "currency": "SAR"}."""
    if isinstance(value, dict):
        value = value.get("amount")
    try:
        return Decimal(str(value)) if value not in (None, "") else None
    except InvalidOperation:
        return None


def _currency(value) -> str:
    return value.get("currency", "SAR") if isinstance(value, dict) else "SAR"


def shelf_price(item: dict, includes_vat: bool) -> Decimal | None:
    """The VAT-inclusive price: the sale price when it is set and lower."""
    price = _amount(item.get("price"))
    sale = _amount(item.get("sale_price"))
    if sale is not None and sale > 0 and (price is None or sale < price):
        price = sale
    if price is None or price <= 0:
        return None
    return q(price if includes_vat else price * VAT_RATE)


def _names(item: dict) -> dict:
    """Arabic text goes to name_ar, anything else to name_en."""
    name = (item.get("name") or "").strip()[:200]
    if not name:
        return {}
    if ARABIC_LETTERS.search(name):
        return {"name_ar": name}
    return {"name_en": name}


def _weight_g(item: dict) -> int | None:
    weight = _amount(item.get("weight"))
    if not weight or weight <= 0:
        return None
    unit = GRAMS_PER_UNIT.get(str(item.get("weight_type") or "kg").lower(), Decimal("1000"))
    return int(weight * unit)


def _suggested_cost(item: dict, product: Product, today) -> Decimal | None:
    """Salla's cost price in SAR, or None (unset, zero, other currency, or already in use)."""
    raw = item.get("cost_price")
    cost = _amount(raw)
    if cost is None or cost <= 0 or _currency(raw) != "SAR":
        return None
    cost = q(cost)
    if product.pk:
        current = product.cost_on(today)
        if current is not None and current.purchase == cost and current.currency == "SAR":
            return None  # the seller already uses this number; do not nag again
    return cost


def _find_product(account, external_id: str, sku: str):
    """The linked product, else a manual product with the same SKU (link it, never
    duplicate), else None."""
    products = Product.objects.for_account(account)
    linked = products.filter(source="salla", external_id=external_id).first()
    if linked or not sku:
        return linked
    return products.filter(sku=sku).exclude(source="salla").first()


def _sku_free(account, sku: str, product: Product) -> bool:
    others = Product.objects.for_account(account).filter(sku=sku)
    return not others.exclude(pk=product.pk).exists()


@transaction.atomic
def _sync_item(connection, item: dict, channel: Channel, result: SyncResult) -> None:
    account = connection.account
    external_id = str(item.get("id", ""))
    names = _names(item)
    if not external_id or not names:
        result.skipped += 1
        return
    price = shelf_price(item, connection.prices_include_vat)
    sku = str(item.get("sku") or "").strip()[:64]
    barcode = str(item.get("gtin") or item.get("mpn") or "").strip()[:64]

    product = _find_product(account, external_id, sku)
    is_new = product is None
    if is_new:
        product = Product(account=account, weight_g=_weight_g(item))
    product.source, product.external_id = "salla", external_id
    # Only the name Salla sent is replaced; the other language stays as the seller left it.
    for field, value in names.items():
        setattr(product, field, value)
    if sku and _sku_free(account, sku, product):
        product.sku = sku
    product.barcode = barcode or product.barcode
    product.suggested_cost = _suggested_cost(item, product, timezone.localdate())
    product.suggested_cost_currency = "SAR" if product.suggested_cost is not None else ""
    product.save()

    if price is not None:
        listing = Listing.objects.for_account(account).filter(
            product=product, channel=channel).first()
        if listing is None:
            Listing.objects.create(account=account, product=product, channel=channel,
                                   price=price)
        elif listing.price != price:
            listing.price = price
            listing.save(update_fields=["price"])
    if is_new:
        result.created += 1
    else:
        result.updated += 1


def sync_products(connection, http=None, sleeper=None) -> SyncResult:
    """Import every Salla product into the connection's account. Safe to repeat."""
    kwargs = {"sleeper": sleeper} if sleeper else {}
    salla = SallaClient(connection, http=http, **kwargs)
    channel = Channel.objects.get(code="salla")
    result = SyncResult()
    page = 1
    while page:
        items, page = salla.list_products(page)
        for item in items:
            _sync_item(salla.connection, item, channel, result)
    salla.connection.last_sync_at = timezone.now()
    salla.connection.last_error = ""
    salla.connection.save(update_fields=["last_sync_at", "last_error"])
    return result


def run_first_sync(connection):
    """Import products after a new connection. A failure is recorded on the connection
    and never breaks the connect flow. (Task 8 adds orders.)"""
    try:
        return sync_products(connection)
    except Exception as error:  # noqa: BLE001 - shown to the seller as "last error"
        connection.last_error = f"First sync failed: {error}"[:500]
        connection.save(update_fields=["last_error"])
        return None
