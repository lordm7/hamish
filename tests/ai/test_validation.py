from decimal import Decimal

from ai.validation import (
    domain_of,
    normalise_url,
    parse_price,
    platform_for,
    validate_offers,
)


def test_normalise_url_variants():
    expected = "https://noon.com/saudi-en/x"
    assert normalise_url("http://www.noon.com/saudi-en/x/?utm_source=a#top") == expected
    assert normalise_url("https://noon.com/saudi-en/x") == expected
    assert normalise_url("https://noon.com/saudi-en/x/?ref=abc") == expected
    assert normalise_url("ftp://a.com/x") is None
    assert normalise_url("https://a.com/p?b=2&a=1") == "https://a.com/p?a=1&b=2"


def test_platform_for():
    cases = {
        "amazon.sa": "amazon_sa",
        "noon.com": "noon",
        "techzone.salla.sa": "salla",
        "shop.zid.store": "zid",
        "x.myshopify.com": "shopify",
        "instagram.com": "instagram",
        "tiktok.com": "tiktok",
        "extra.com": "web",
    }
    for domain, platform in cases.items():
        assert platform_for(domain) == platform


def test_parse_price():
    assert parse_price(129) == Decimal("129.00")
    assert parse_price("1,299.00") == Decimal("1299.00")
    assert parse_price("١٢٩") == Decimal("129.00")
    assert parse_price("129 SAR") == Decimal("129.00")
    assert parse_price("129 ر.س") == Decimal("129.00")
    assert parse_price("free") is None
    assert parse_price(0) is None
    assert parse_price("-5") is None
    assert parse_price("1" + "0" * 30) is None  # too big to be a real price


def test_validate_keeps_only_grounded_sar_offers():
    raw = [
        {"url": "https://www.noon.com/saudi-en/a", "price": 99, "currency": "SAR"},
        {"url": "https://www.amazon.sa/dp/B1", "price": 124},
        {"url": "https://fake-shop.com/x", "price": 80},
        {"url": "https://www.noon.com/saudi-en/b", "price": 30, "currency": "USD"},
        {"url": "https://www.noon.com/saudi-en/c", "price": "n/a"},
        {"url": "https://www.noon.com/saudi-en/a?utm_x=1", "price": 95},
    ]
    kept, dropped = validate_offers(raw, {"noon.com", "amazon.sa"})
    assert len(kept) == 2
    assert dropped == 3
    assert kept[0].price == Decimal("99.00")  # first duplicate wins
    assert kept[1].url == "https://amazon.sa/dp/B1"


def test_validate_accepts_subdomain_but_not_lookalike():
    raw = [
        {"url": "https://shop.noon.com/a", "price": 10},
        {"url": "https://evilnoon.com/a", "price": 10},
    ]
    kept, dropped = validate_offers(raw, {"noon.com"})
    assert [o.url for o in kept] == ["https://shop.noon.com/a"]
    assert dropped == 1


def test_validate_drops_non_dict_items_instead_of_crashing():
    raw = ["text", None, ["x"], {"url": "https://noon.com/a", "price": 5}]
    kept, dropped = validate_offers(raw, {"noon.com"})
    assert len(kept) == 1
    assert dropped == 3


def _raw(**over):
    item = {"url": "https://noon.com/x", "title": "T", "store": "Noon", "price": 10,
            "currency": "SAR"}
    item.update(over)
    return item


def test_malformed_url_is_dropped_not_raised():
    assert normalise_url("http://[noon.com/x") is None
    assert domain_of("http://[noon.com/x") == ""
    offers, dropped = validate_offers([_raw(url="http://[noon.com/x")], {"noon.com"})
    assert offers == [] and dropped == 1


def test_overlong_url_dropped():
    url = "https://noon.com/" + "a" * 500
    offers, dropped = validate_offers([_raw(url=url)], {"noon.com"})
    assert offers == [] and dropped == 1


def test_overlong_domain_dropped():
    domain = "a" * 201 + ".com"
    offers, dropped = validate_offers([_raw(url=f"https://{domain}/x")], {domain})
    assert offers == [] and dropped == 1


def test_title_and_store_truncated():
    offers, _ = validate_offers([_raw(title="t" * 400, store="s" * 300)], {"noon.com"})
    assert len(offers[0].title) == 300 and len(offers[0].store_name) == 200


def test_null_title_and_store_become_empty():
    offers, _ = validate_offers([_raw(title=None, store=None)], {"noon.com"})
    assert offers[0].title == ""
    assert offers[0].store_name == "noon.com"  # falls back to the domain


def test_store_key_is_read_with_store_name_fallback():
    a, _ = validate_offers([_raw(store="Noon KSA")], {"noon.com"})
    b, _ = validate_offers([_raw(store=None, store_name="Legacy")], {"noon.com"})
    assert a[0].store_name == "Noon KSA" and b[0].store_name == "Legacy"
