"""Checks every offer must pass before we keep it.

The search model can invent shops and prices, so we only keep an offer whose link
points at a domain the search actually cited, whose price parses, and whose
currency is SAR.
"""

import re
from decimal import Decimal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from ai.offers import FoundOffer
from pricing.money import parse_money, q

# Query keys that only track clicks; they never change which product a link shows.
_TRACKING_KEYS = {"ref", "fbclid", "gclid"}
# Anything above this is model garbage, not a shelf price.
MAX_PRICE = Decimal("10000000")
# Longest values the CompetitorOffer columns hold (market/models.py).
MAX_URL, MAX_DOMAIN, MAX_TITLE, MAX_STORE = 500, 200, 300, 200
# Text around a price that we strip before parsing ("129 SAR", "129 ر.س").
_CURRENCY_WORDS = re.compile(r"SAR|ر\.س|ريال", re.IGNORECASE)


def domain_of(url: str) -> str:
    """The host of a URL, lower-case and without a leading "www."."""
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:  # e.g. "http://[bad": the model's output is not trusted
        return ""
    return host.removeprefix("www.")


def normalise_url(url: str) -> str | None:
    """Canonical form of a link so the same page is never stored twice.

    https, lower-case host without www, no trailing slash, no fragment, no tracking
    query keys; other keys are sorted. Returns None for non-http(s) or hostless links.
    """
    url = url.strip()
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme not in ("http", "https"):
        return None
    host = domain_of(url)
    if not host:
        return None
    path = parts.path.rstrip("/") or "/"
    pairs = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.startswith("utm_") and k not in _TRACKING_KEYS
    ]
    query = urlencode(sorted(pairs))
    return urlunsplit(("https", host, path, query, ""))


def _is_or_under(domain: str, base: str) -> bool:
    """True when `domain` is `base` or a subdomain of it."""
    return domain == base or domain.endswith("." + base)


def platform_for(domain: str) -> str:
    """Which sales platform a domain belongs to (used to label offers)."""
    platforms = (
        ("amazon.sa", "amazon_sa"),
        ("noon.com", "noon"),
        ("salla.sa", "salla"),
        ("zid.store", "zid"),
        ("myshopify.com", "shopify"),
        ("instagram.com", "instagram"),
        ("tiktok.com", "tiktok"),
    )
    for base, platform in platforms:
        if _is_or_under(domain, base):
            return platform
    return "web"


def parse_price(value: object) -> Decimal | None:
    """A positive SAR price rounded to halalas, or None if it can't be read."""
    if isinstance(value, bool) or value is None:
        return None
    text = _CURRENCY_WORDS.sub("", str(value)).replace(" ", "")
    try:
        amount = parse_money(text)
    except ValueError:
        return None
    # Reject zero and absurd sizes (rounding a huge number would raise).
    if amount <= 0 or amount > MAX_PRICE:
        return None
    return q(amount)


def _text(value: object) -> str:
    """A model-supplied text field: None becomes "" (never the word "None")."""
    return "" if value is None else str(value)


def validate_offers(raw: list[dict], source_domains: set[str]) -> tuple[list[FoundOffer], int]:
    """Keep only grounded SAR offers. Returns (kept offers, number dropped).

    Duplicates (same normalised URL) are merged, first one wins, and are not counted
    as dropped.
    """
    kept: dict[str, FoundOffer] = {}
    dropped = 0
    for item in raw:
        if not isinstance(item, dict):  # messy model output: count it, never crash
            dropped += 1
            continue
        url = normalise_url(str(item.get("url", "")))
        price = parse_price(item.get("price"))
        currency = str(item.get("currency", "SAR")).upper()
        grounded = url is not None and any(
            _is_or_under(domain_of(url), d) for d in source_domains
        )
        # Too long for the database columns: treat as garbage.
        too_long = url is not None and (len(url) > MAX_URL or len(domain_of(url)) > MAX_DOMAIN)
        if not (grounded and not too_long and price is not None and currency == "SAR"):
            dropped += 1
            continue
        if url in kept:
            continue
        kept[url] = FoundOffer(
            url=url,
            title=_text(item.get("title"))[:MAX_TITLE],
            # The prompt asks for "store"; "store_name" is accepted too.
            store_name=(_text(item.get("store") or item.get("store_name")) or domain_of(url))[
                :MAX_STORE
            ],
            price=price,
        )
    return list(kept.values()), dropped
