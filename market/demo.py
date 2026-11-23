"""Canned competitor offers for the two demo sellers (seed_demo).

DEMO VALUES: made-up shops and prices, chosen so the demo shows every market verdict:
  * best, with room to raise the price  -> USB-C Hub 7-in-1 (cheapest competitor 152)
  * cheaper (still on target at their price) -> Power Bank (Salla listing), Incense Burner
  * squeezed (below the target margin)  -> Wireless Earbuds (Salla), Wooden Serving Tray
  * losing (no profit at their price)    -> Portable SSD, Wooden Serving Tray (noon)
  * no data (only unconfirmed matches)   -> Keyboard and Mouse, Smartwatch Strap, Table Lamp
tests/catalog/test_seed_demo.py proves this with the real verdict rules.

Two uses:
  * seed_demo writes these offers straight into the database (no search is run) and
    marks the URLs in DEMO_CONFIRMED_URLS as confirmed; the rest wait for the seller.
  * FakeOfferProvider(DEMO_CATALOG) answers a demo account's "Check now" with the same
    offers (market.providers.provider_for), so a demo check refreshes them.
The links use the platforms' real domains with "demo" paths: they are not real pages.
"""

from decimal import Decimal

from ai.offers import FoundOffer


def _offer(title, url, store, price):
    return FoundOffer(url=url, title=title, store_name=store, price=Decimal(price))


HUB = "USB-C Hub 7-in-1"
POWER_BANK = "Power Bank 10,000 mAh"
EARBUDS = "Wireless Earbuds with Charging Case"
SSD = "Portable SSD 1 TB"
KEYBOARD = "Wireless Keyboard and Mouse Set"
STRAP = "Silicone Smartwatch Strap"
INCENSE = "Ceramic Incense Burner"
TRAY = "Wooden Serving Tray"
LAMP = "Bedside Table Lamp"

# Keyed by the product's English name (what FakeOfferProvider looks up).
DEMO_CATALOG: dict[str, list[FoundOffer]] = {
    # --- Electronics seller (target margin 20%) ---
    HUB: [
        _offer(HUB, "https://noon.com/saudi-en/demo-usb-c-hub-7-in-1", "Noon", "152.00"),
        _offer(HUB, "https://amazon.sa/dp/DEMOHUB007", "Amazon.sa", "158.00"),
    ],
    POWER_BANK: [
        _offer(POWER_BANK, "https://noon.com/saudi-en/demo-power-bank-10000", "Noon", "105.00"),
        _offer(POWER_BANK, "https://amazon.sa/dp/DEMOPB1000", "Amazon.sa", "112.00"),
    ],
    EARBUDS: [
        _offer(EARBUDS, "https://demo-gadgets.salla.sa/p/demo-wireless-earbuds",
               "Gadget Corner (demo)", "122.00"),
    ],
    SSD: [
        _offer(SSD, "https://amazon.sa/dp/DEMOSSD1TB", "Amazon.sa", "289.00"),
    ],
    KEYBOARD: [
        _offer(KEYBOARD, "https://amazon.sa/dp/DEMOKBM001", "Amazon.sa", "95.00"),
    ],
    STRAP: [
        _offer(STRAP, "https://noon.com/saudi-en/demo-silicone-watch-strap", "Noon", "35.00"),
    ],
    # --- Home seller (target margin 25%) ---
    INCENSE: [
        _offer(INCENSE, "https://demo-home-store.salla.sa/p/demo-ceramic-incense-burner",
               "Bait Al Oud (demo)", "82.00"),
    ],
    TRAY: [
        _offer(TRAY, "https://noon.com/saudi-en/demo-wooden-serving-tray", "Noon", "55.00"),
    ],
    LAMP: [
        _offer(LAMP, "https://noon.com/saudi-en/demo-bedside-lamp", "Noon", "109.00"),
        _offer(LAMP, "https://amazon.sa/dp/DEMOLAMP01", "Amazon.sa", "115.00"),
    ],
}

# The offers seed_demo marks as confirmed ("yes, this is my product"). Every other offer
# above stays pending, so the demo also shows matches waiting for the seller.
DEMO_CONFIRMED_URLS = frozenset({
    "https://noon.com/saudi-en/demo-usb-c-hub-7-in-1",
    "https://amazon.sa/dp/DEMOHUB007",
    "https://noon.com/saudi-en/demo-power-bank-10000",
    "https://amazon.sa/dp/DEMOPB1000",
    "https://demo-gadgets.salla.sa/p/demo-wireless-earbuds",
    "https://amazon.sa/dp/DEMOSSD1TB",
    "https://demo-home-store.salla.sa/p/demo-ceramic-incense-burner",
    "https://noon.com/saudi-en/demo-wooden-serving-tray",
})
