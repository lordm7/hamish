from decimal import Decimal

from ai.validation import normalise_url, parse_price, platform_for, validate_offers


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
