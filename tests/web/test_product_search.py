"""The product list's search, filters and sorting, and the quick-add form."""

from decimal import Decimal

import pytest
from django.urls import reverse

from catalog.models import Listing, Product
from tests.factories import make_cost, make_listing, make_product

pytestmark = pytest.mark.django_db

HX = {"HTTP_HX_REQUEST": "true"}


@pytest.fixture
def seller(client, two_accounts):
    """A logged-in client for seller A. Returns (client, account A, account B)."""
    account_a, account_b = two_accounts
    client.force_login(account_a.memberships.get().user)
    return client, account_a, account_b


def names_on_page(html):
    """The English names shown in the results table, in the order they appear."""
    names = ("Zeta Kettle", "Alpha Mug", "Lamp", "Brush", "Scarf", "Ahmed bag", "Other")
    found = [(html.index(f">{name}</a>"), name) for name in names if f">{name}</a>" in html]
    return [name for _position, name in sorted(found)]


def test_search_finds_by_english_name_sku_and_asin(seller):
    client, account, _ = seller
    make_product(account, sku="KET-1", name_en="Zeta Kettle", asin="B0KETTLE1")
    make_product(account, sku="MUG-2", name_en="Alpha Mug")
    for term, expected in (("kettle", "Zeta Kettle"), ("mug-2", "Alpha Mug"),
                           ("b0kettle", "Zeta Kettle")):
        html = client.get(reverse("product_list"), {"q": term}).content.decode()
        assert names_on_page(html) == [expected]


def test_arabic_search_ignores_letter_forms(seller):
    client, account, _ = seller
    make_product(account, sku="A-1", name_en="Ahmed bag", name_ar="أحمد حقيبة")
    make_product(account, sku="A-2", name_en="Other", name_ar="سماعة")
    html = client.get(reverse("product_list"), {"q": "احمد"}).content.decode()
    assert names_on_page(html) == ["Ahmed bag"]


def test_search_with_no_match_says_so_and_offers_to_clear(seller):
    client, account, _ = seller
    make_product(account, sku="A-3", name_en="Mug")
    html = client.get(reverse("product_list"), {"q": "zzz"}).content.decode()
    assert "No products match these filters" in html
    assert reverse("product_list") in html


def test_channel_filter_only_shows_products_listed_there(seller):
    client, account, _ = seller
    on_noon = make_product(account, sku="N-1", name_en="Alpha Mug")
    make_listing(on_noon, channel_code="noon")
    on_amazon = make_product(account, sku="N-2", name_en="Zeta Kettle")
    make_listing(on_amazon, channel_code="amazon_sa")
    html = client.get(reverse("product_list"), {"channel": "noon"}).content.decode()
    assert names_on_page(html) == ["Alpha Mug"]


def test_unknown_channel_is_ignored(seller):
    client, account, _ = seller
    make_product(account, sku="N-3", name_en="Lamp")
    html = client.get(reverse("product_list"), {"channel": "nope"}).content.decode()
    assert names_on_page(html) == ["Lamp"]


def test_no_cost_filter_hides_products_with_a_cost(seller):
    client, account, _ = seller
    costed = make_product(account, sku="C-1", name_en="Brush")
    make_cost(costed, purchase="10")
    make_product(account, sku="C-2", name_en="Scarf")
    html = client.get(reverse("product_list"), {"nocost": "1"}).content.decode()
    assert names_on_page(html) == ["Scarf"]


def test_sort_by_name(seller):
    client, account, _ = seller
    make_product(account, sku="S-1", name_en="Zeta Kettle")
    make_product(account, sku="S-2", name_en="Alpha Mug")
    html = client.get(reverse("product_list"), {"sort": "name"}).content.decode()
    assert names_on_page(html) == ["Alpha Mug", "Zeta Kettle"]


def test_count_line_shows_matches_of_total(seller):
    client, account, _ = seller
    make_product(account, sku="T-1", name_en="Alpha Mug")
    make_product(account, sku="T-2", name_en="Zeta Kettle")
    html = client.get(reverse("product_list"), {"q": "mug"}).content.decode()
    assert "<bdi>1</bdi> of <bdi>2</bdi> products" in html


def test_pages_keep_the_filters(seller):
    client, account, _ = seller
    for number in range(30):
        make_product(account, sku=f"P-{number:02d}", name_en=f"Mug {number:02d}")
    html = client.get(reverse("product_list"), {"q": "mug"}).content.decode()
    assert "?q=mug&amp;page=2" in html


def test_htmx_search_returns_only_the_results(seller):
    client, account, _ = seller
    make_product(account, sku="H-1", name_en="Alpha Mug")
    response = client.get(reverse("product_list"), {"q": "mug"}, **HX)
    html = response.content.decode()
    assert response.status_code == 200
    assert "<html" not in html
    assert "<table" in html
    assert "Alpha Mug" in html
    assert "HX-Request" in response["Vary"]


def test_list_shows_channel_tags(seller):
    client, account, _ = seller
    product = make_product(account, sku="G-1", name_en="Alpha Mug")
    make_listing(product, channel_code="noon")
    html = client.get(reverse("product_list")).content.decode()
    assert Listing.objects.for_account(account).count() == 1
    assert '<span class="badge badge-neutral">Noon</span>' in html


# --- Quick add -----------------------------------------------------------------------


def quick_add(client, **overrides):
    data = {
        "name_en": "Kettle", "name_ar": "", "sku": "QA-1",
        "amazon_price": "99", "amazon_id": "b0kettle", "noon_price": "", "noon_id": "",
        "salla_price": "", "shop_price": "",
    }
    data.update(overrides)
    return client.post(reverse("product_create"), data)


def test_quick_add_creates_the_product_and_its_channels(seller):
    client, account, _ = seller
    response = quick_add(client, noon_price="89", noon_id="NOON-1")
    assert response.status_code == 302
    product = Product.objects.for_account(account).get(sku="QA-1")
    assert product.asin == "B0KETTLE"
    assert product.noon_sku == "NOON-1"
    prices = {
        listing.channel.code: listing.price
        for listing in Listing.objects.for_account(account).filter(product=product)
    }
    assert prices == {"amazon_sa": Decimal("99"), "noon": Decimal("89")}


def test_quick_add_needs_a_sku(seller):
    client, account, _ = seller
    response = quick_add(client, sku="")
    assert response.status_code == 200
    assert "Enter a SKU." in response.content.decode()
    assert Product.objects.for_account(account).count() == 0


def test_quick_add_refuses_a_sku_already_in_the_account(seller):
    client, account, _ = seller
    make_product(account, sku="QA-1", name_en="Old")
    response = quick_add(client)
    assert "You already have a product with this SKU." in response.content.decode()
    assert Product.objects.for_account(account).count() == 1


def test_quick_add_price_must_be_above_zero(seller):
    client, account, _ = seller
    response = quick_add(client, amazon_price="0")
    assert "The price must be more than 0." in response.content.decode()
    assert Product.objects.for_account(account).count() == 0


def test_quick_add_needs_a_name(seller):
    client, account, _ = seller
    response = quick_add(client, name_en="")
    assert "Enter an English or an Arabic name." in response.content.decode()
    assert Product.objects.for_account(account).count() == 0
