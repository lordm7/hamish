"""Salla product and order sync (read-only).

Each Salla product becomes a Hamish Product (matched on account + source "salla" +
external_id, so running the sync again never duplicates) with one Listing on the Salla
channel. Salla's `cost_price` is only a SUGGESTION on the product: it becomes a real
ProductCost only when the seller confirms it. Later syncs refresh just the name, SKU,
barcode, Salla price and the suggestion; everything the seller edited stays.
"""

import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from catalog.models import Channel, Listing, Product
from integrations.models import OrderLine
from integrations.salla.client import SallaClient
from integrations.salla.pii import strip_order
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


# --- Orders -------------------------------------------------------------------------------

# Salla order status slugs (https://docs.salla.dev/ -> Orders, "order statuses"). Salla's
# store owners can rename statuses but the slug of the built-in ones is fixed. Our own
# status values: "completed" (counted), "cancelled" (0 units), "refunded" (units counted,
# all of them refunded), "pending" (not yet shipped or paid: counts nothing yet).
COMPLETED_SLUGS = {"completed", "delivered", "shipped"}
CANCELLED_SLUGS = {"canceled", "cancelled", "restored", "restoring"}  # Salla spells it "canceled"
REFUNDED_SLUGS = {"refunded"}
DEFAULT_ORDER_DAYS = 90


def order_status(slug: str) -> str:
    if slug in COMPLETED_SLUGS:
        return "completed"
    if slug in CANCELLED_SLUGS:
        return "cancelled"
    if slug in REFUNDED_SLUGS:
        return "refunded"
    return "pending"


def _dec(text: str) -> Decimal:
    try:
        return Decimal(text)
    except InvalidOperation:
        return Decimal("0")


@transaction.atomic
def upsert_order(connection, order: dict) -> int:
    """Store one Salla order as OrderLines (one per item). The raw order is stripped of
    every customer field FIRST. Safe to repeat: a changed status or quantity updates the
    same rows. Returns the number of lines written."""
    clean = strip_order(order)
    account = connection.account
    try:
        ordered_on = date.fromisoformat(clean["date"])
    except ValueError:
        return 0
    if not clean["id"]:
        return 0
    channel = Channel.objects.get(code="salla")
    status = order_status(clean["status"])
    items = [i for i in clean["items"] if i["id"]]
    # The cash-on-delivery fee belongs to the order; share it evenly over its lines.
    cod_share = q(_dec(clean["cod_fee"]) / len(items)) if items else Decimal("0")
    products = Product.objects.for_account(account)
    touched = 0
    for item in items:
        product = None
        if item["product_id"]:
            product = products.filter(source="salla", external_id=item["product_id"]).first()
        quantity = item["quantity"]
        per_unit_discount = q(_dec(item["discount"]) / quantity) if quantity else Decimal("0")
        OrderLine.objects.for_account(account).update_or_create(
            account=account, provider="salla", external_order_id=clean["id"],
            external_item_id=item["id"],
            defaults=dict(
                product=product, channel=channel, ordered_on=ordered_on, status=status,
                quantity=quantity,
                refunded_quantity=quantity if status == "refunded" else 0,
                unit_price_ex_vat=q(_dec(item["price_ex_tax"])),
                unit_discount_ex_vat=per_unit_discount, cod_fee_share=cod_share,
            ),
        )
        touched += 1
    return touched


def sync_orders(connection, since: date | None = None, http=None, sleeper=None) -> SyncResult:
    """Import Salla orders from `since` (default: 90 days ago). Safe to repeat."""
    since = since or date.today() - timedelta(days=DEFAULT_ORDER_DAYS)
    kwargs = {"sleeper": sleeper} if sleeper else {}
    salla = SallaClient(connection, http=http, **kwargs)
    result = SyncResult()
    page = 1
    while page:
        listed, page = salla.list_orders(page, from_date=since)
        for entry in listed:
            # The list has no items, so each order is fetched in full, then stripped.
            order_id = entry.get("id") if isinstance(entry, dict) else None
            if not order_id:
                result.skipped += 1
                continue
            written = upsert_order(salla.connection, salla.get_order(str(order_id)))
            result.updated += written
            result.skipped += 0 if written else 1
    salla.connection.last_sync_at = timezone.now()
    salla.connection.last_error = ""
    salla.connection.save(update_fields=["last_sync_at", "last_error"])
    return result


def sync_store(connection, http=None, sleeper=None) -> None:
    """Products first (so orders can link to them), then orders."""
    if connection.is_demo:  # seed_demo's make-believe store: never call the network
        return
    sync_products(connection, http=http, sleeper=sleeper)
    sync_orders(connection, http=http, sleeper=sleeper)


def run_first_sync(connection):
    """Import products and orders after a new connection. A failure is recorded on the
    connection and never breaks the connect flow."""
    try:
        return sync_store(connection)
    except Exception as error:  # noqa: BLE001 - shown to the seller as "last error"
        connection.last_error = f"First sync failed: {error}"[:500]
        connection.save(update_fields=["last_error"])
        return None
