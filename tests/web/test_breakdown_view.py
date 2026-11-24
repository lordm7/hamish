"""Task 9: the profit breakdown card per listing and the inline target-price calculator.

The worked example (Task 2) runs through every layer here: price 99, referral 15%,
fulfilment 12 (entered by the seller), costs 40/5/3/2, VAT-registered seller
-> profit 9.24, margin 10.73%; target 20% margin -> 113.62; with ads 5 and
returns 8% x 25 -> profit 2.24.
"""

import re
from decimal import Decimal

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from catalog.services import listing_target_price
from pricing.engine import Target
from tests.factories import make_cost, make_listing, make_product, make_schedule

pytestmark = pytest.mark.django_db

HX = {"HTTP_HX_REQUEST": "true"}
UNREACHABLE = "Not reachable with these fees and costs"


@pytest.fixture
def seller(client, two_accounts):
    """A logged-in client for seller A. Returns (client, account A, account B)."""
    account_a, account_b = two_accounts
    client.force_login(account_a.memberships.get().user)
    return client, account_a, account_b


def worked_example(account, **listing_fields):
    """The worked example built from database rows (same as tests/catalog/test_services)."""
    account.vat_registered = True
    account.save()
    make_schedule(referral_pct=Decimal("0.15"))  # amazon_sa, verified on 1 Nov 2026
    product = make_product(account)
    make_cost(product, purchase="40", inbound="5", customs="3", packaging="2")
    fields = {"fulfilment_fee_override": Decimal("12"), **listing_fields}
    return make_listing(product, price="99", **fields)


def detail_html(client, product, lang="en"):
    url = reverse("product_detail", args=[product.pk])
    if lang != "en":
        url = url.replace("/en/", f"/{lang}/", 1)
    response = client.get(url)
    assert response.status_code == 200
    return response.content.decode()


def card(html, listing):
    """Only the breakdown card of one listing (between its id and its end marker)."""
    start = html.index(f'id="breakdown-{listing.pk}"')
    end = html.index(f"<!-- /breakdown-{listing.pk} -->", start)
    return html[start:end]


def text(html):
    """The page text without tags (amounts sit in <span class="money"> inside sentences)."""
    return re.sub(r"<[^>]+>", "", html)


def target_url(listing):
    return reverse("listing_target", args=[listing.pk])


# --- The brief's tests ------------------------------------------------------------------


def test_detail_shows_worked_example_numbers(seller):
    client, account, _ = seller
    listing = worked_example(account)
    html = card(detail_html(client, listing.product), listing)
    assert "9.24" in html
    assert "10.73" in html


def test_ads_and_returns_lines_shown(seller):
    client, account, _ = seller
    listing = worked_example(account)
    product = listing.product
    product.ad_cost_per_unit = Decimal("5")
    product.return_rate_pct = Decimal("8")
    product.cost_per_return = Decimal("25")
    product.save()
    html = card(detail_html(client, product), listing)
    assert "2.24" in html
    rows = waterfall_rows(html)
    assert rows["Ads per unit sold"] == "−5.00"
    assert rows["Returns allowance"] == "−2.00"


def test_fee_source_labels_shown(seller):
    client, account, _ = seller
    listing = worked_example(account)
    html = card(detail_html(client, listing.product), listing)
    assert "fee table (verified on <bdi>1 Nov 2026</bdi>)" in html  # referral
    assert "entered by seller" in html  # the listing's own fulfilment fee


def test_detail_shows_estimate_and_verified_date(seller):
    client, account, _ = seller
    listing = worked_example(account)
    html = card(detail_html(client, listing.product), listing)
    assert "Estimate · fees verified on <bdi>1 Nov 2026</bdi>" in html


def test_fees_missing_warning_rendered(seller):
    client, account, _ = seller
    product = make_product(account)
    make_cost(product, purchase="40")
    listing = make_listing(product, channel_code="noon", price="99")  # noon: no schedule
    html = card(detail_html(client, product), listing)
    assert "badge-unknown" in html
    assert "Fees unknown" in html
    assert "Some fees are unknown, so the real profit is probably lower." in html
    # Unknown fee rows say so, never a silent 0.00.
    assert "Unknown: add your rate in Settings" in html
    assert "not counted" in html


def test_target_endpoint_returns_113_62(seller):
    client, account, _ = seller
    listing = worked_example(account)
    response = client.post(target_url(listing), {"kind": "margin_pct", "value": "20"}, **HX)
    assert response.status_code == 200
    html = response.content.decode()
    assert "113.62" in html
    assert "to reach 20% margin" in text(html)
    assert "+14.62" in html  # 113.62 - 99.00, compared with the current price
    assert "<html" not in html  # an HTMX partial, not a full page


def test_target_unreachable_message(seller):
    client, account, _ = seller
    listing = worked_example(account)
    response = client.post(target_url(listing), {"kind": "margin_pct", "value": "100"}, **HX)
    assert response.status_code == 200
    assert UNREACHABLE in response.content.decode()


def test_target_endpoint_isolation_404(seller):
    client, _, account_b = seller
    other = worked_example(account_b)
    data = {"kind": "margin_pct", "value": "20"}
    assert client.post(target_url(other), data, **HX).status_code == 404
    assert client.post(target_url(other), data).status_code == 404


# --- Ruling tests -----------------------------------------------------------------------


def waterfall_rows(html):
    """{row label: amount text} for the waterfall rows in `html` ("not counted" if unknown)."""
    rows = {}
    for chunk in html.split('<div class="waterfall-row')[1:]:
        label_html = re.search(r'<span class="waterfall-label[^"]*">(.*?)</span>\s*'
                               r'<span class="waterfall-amount">', chunk, re.S).group(1)
        label_html = label_html.split('<span class="badge')[0]  # drop the status badge
        label = re.sub(r"<[^>]+>", "", label_html).strip()
        if "waterfall-unknown" in chunk:
            rows[label] = "not counted"
        else:
            rows[label] = re.search(r'<span class="money">(.*?)</span>', chunk).group(1)
    return rows


def test_waterfall_order_and_amounts_registered(seller):
    client, account, _ = seller
    listing = worked_example(account)
    html = card(detail_html(client, listing.product), listing)
    rows = waterfall_rows(html)
    assert list(rows) == [
        "Sale price, VAT included",
        "VAT 15%",
        "Referral fee",
        "Payment fee",
        "Fulfilment fee · Self-ship",
        "Product cost (landed)",
        "Ads per unit sold",
        "Returns allowance",
        "Profit per sale",
    ]
    assert rows["Sale price, VAT included"] == "99.00"
    assert rows["VAT 15%"] == "−12.91"
    assert rows["Referral fee"] == "−14.85"
    assert rows["Fulfilment fee · Self-ship"] == "−12.00"
    assert rows["Product cost (landed)"] == "−50.00"
    assert rows["Profit per sale"] == "9.24"
    assert "Fixed fee" not in html  # 0 and from the table: hidden


def test_margin_and_roi_shown(seller):
    client, account, _ = seller
    listing = worked_example(account)
    html = card(detail_html(client, listing.product), listing)
    assert "10.73%" in html  # 9.24 / 86.09
    assert "18.48%" in html  # ROI: 9.24 / 50.00


def test_not_registered_shows_no_output_vat_and_fee_vat_cost(seller):
    client, account, _ = seller
    listing = worked_example(account)
    account.vat_registered = False
    account.save()
    html = card(detail_html(client, listing.product), listing)
    rows = waterfall_rows(html)
    assert "No VAT registration: no output VAT" in rows
    assert "VAT 15%" not in rows
    # 15% of (14.85 + 0 + 0 + 12.00) = 4.03, a real cost when VAT is not reclaimable.
    assert rows["VAT on fees (not reclaimable)"] == "−4.03"
    # 99.00 - 14.85 - 12.00 - 4.03 - 50.00 = 18.12; margin 18.12 / 99.00; ROI 18.12 / 50.00
    assert rows["Profit per sale"] == "18.12"
    assert "18.30%" in html
    assert "36.24%" in html


def test_fixed_fee_shown_when_not_zero(seller):
    client, account, _ = seller
    product = make_product(account)
    make_schedule(fixed_fee=Decimal("2.50"))
    listing = make_listing(product, price="99")
    rows = waterfall_rows(card(detail_html(client, product), listing))
    assert rows["Fixed fee"] == "−2.50"


def test_own_shipping_row_and_fulfilment_method_label(seller):
    client, account, _ = seller
    product = make_product(account)
    make_schedule()
    listing = make_listing(product, price="99", fulfilment_method="fba",
                           fulfilment_fee_override=Decimal("9"), own_shipping=Decimal("4"))
    rows = waterfall_rows(card(detail_html(client, product), listing))
    assert rows["Product cost (landed)"] == "not counted"  # no cost entered
    assert rows["Fulfilment fee · FBA"] == "−9.00"
    assert rows["Your shipping"] == "−4.00"


@pytest.mark.parametrize(
    ("price", "thin_pct", "badge", "word"),
    [
        ("99", "10", "badge-ok", "Profitable"),  # margin 10.73% >= 10
        ("99", "15", "badge-thin", "Thin margin"),  # 10.73% < 15
        ("80", "10", "badge-loss", "Loss"),  # profit < 0
    ],
)
def test_status_badge(seller, price, thin_pct, badge, word):
    client, account, _ = seller
    listing = worked_example(account)
    listing.price = Decimal(price)
    listing.save()
    account.thin_margin_pct = Decimal(thin_pct)
    account.save()
    html = card(detail_html(client, listing.product), listing)
    assert badge in html
    assert word in html


def test_fulfilment_missing_warning_text(seller):
    client, account, _ = seller
    product = make_product(account)  # no weight or size, so no band can match
    make_schedule(fulfilment_method="", bands=[(500, 30, 8)])
    listing = make_listing(product, price="99")
    html = card(detail_html(client, product), listing)
    assert "No size band matches this product" in html
    assert "badge-unknown" in html


def test_no_cost_warning(seller):
    client, account, _ = seller
    product = make_product(account)
    make_schedule()
    listing = make_listing(product, price="99")
    html = card(detail_html(client, product), listing)
    assert "No product cost entered yet" in html


def test_target_accepts_arabic_digits(seller):
    client, account, _ = seller
    listing = worked_example(account)
    response = client.post(target_url(listing), {"kind": "margin_pct", "value": "٢٠"}, **HX)
    assert "113.62" in response.content.decode()


def test_target_profit_sar(seller):
    client, account, _ = seller
    listing = worked_example(account)
    expected = listing_target_price(listing, Target("profit_sar", Decimal("20")))
    response = client.post(target_url(listing), {"kind": "profit_sar", "value": "20"}, **HX)
    html = response.content.decode()
    assert f"{expected:,.2f}" in html
    assert "to make 20.00 SAR profit per sale" in text(html)


def test_target_invalid_input_inline_error(seller):
    client, account, _ = seller
    listing = worked_example(account)
    response = client.post(target_url(listing), {"kind": "profit_sar", "value": "abc"}, **HX)
    assert response.status_code == 200
    html = response.content.decode()
    assert "Enter an amount like 99.50" in html
    assert 'aria-invalid="true"' in html
    assert UNREACHABLE not in html


def test_target_invalid_kind_inline_error(seller):
    client, account, _ = seller
    listing = worked_example(account)
    response = client.post(target_url(listing), {"kind": "nonsense", "value": "20"}, **HX)
    assert response.status_code == 200
    assert "113.62" not in response.content.decode()


def test_target_get_is_405(seller):
    client, account, _ = seller
    listing = worked_example(account)
    assert client.get(target_url(listing)).status_code == 405


def test_target_anonymous_redirects_to_login(client, two_accounts):
    listing = worked_example(two_accounts[0])
    response = client.post(target_url(listing), {"kind": "margin_pct", "value": "20"})
    assert response.status_code == 302
    assert "login" in response.url


def test_target_without_htmx_renders_full_detail_page(seller):
    client, account, _ = seller
    listing = worked_example(account)
    response = client.post(target_url(listing), {"kind": "margin_pct", "value": "20"})
    assert response.status_code == 200
    html = response.content.decode()
    assert "<html" in html  # the whole product page, not a bare partial
    assert "Where you sell it" in html
    assert "113.62" in card(html, listing)  # inside this listing's card


def test_target_result_flags_incomplete_fees(seller):
    client, account, _ = seller
    product = make_product(account)
    make_cost(product, purchase="40")
    listing = make_listing(product, channel_code="noon", price="99")
    response = client.post(target_url(listing), {"kind": "margin_pct", "value": "20"}, **HX)
    assert "Some fees are unknown" in response.content.decode()


def test_listing_section_htmx_response_keeps_breakdown(seller):
    """After an inline listing edit, the swapped-in section still has the cards."""
    client, account, _ = seller
    listing = worked_example(account)
    data = {"channel": str(listing.channel_id), "price": "99.00", "fulfilment_method": "",
            "category_code": "", "fulfilment_fee_override": "12", "own_shipping": "0"}
    response = client.post(reverse("listing_edit", args=[listing.pk]), data, **HX)
    html = response.content.decode()
    assert f'id="breakdown-{listing.pk}"' in html
    assert "9.24" in html


def count_detail_queries(client, product):
    with CaptureQueriesContext(connection) as queries:
        detail_html(client, product)
    return len(queries)


def test_detail_query_count_does_not_grow_per_fee_row(seller, django_assert_max_num_queries):
    """Fees are resolved once per listing: a small, fixed number of queries per card.

    Per listing: fee schedule, band schedule (+ its bands when it has some), seller
    override, actual fees, cost in effect = 5 or 6. Never one per waterfall row.
    """
    client, account, _ = seller
    listing = worked_example(account)
    product = listing.product
    one_listing = count_detail_queries(client, product)

    make_schedule(channel_code="noon", bands=[(500, 30, 8)])
    make_listing(product, channel_code="noon", price="89")
    make_listing(product, channel_code="salla", price="95")
    three_listings = count_detail_queries(client, product)
    # + 1: a Salla listing also asks for its last 30 days of real sales (one query).
    assert three_listings - one_listing <= 2 * 6 + 1

    # 32 for the cards + the Market check section (about 7 queries, none per listing)
    # + 4 for the nav bell + 1 for the sidebar's Salla status (fixed, whatever the
    # number of listings).
    with django_assert_max_num_queries(43):
        html = detail_html(client, product)
    assert html.count('class="breakdown') == 3


def test_detail_renders_in_arabic(seller):
    client, account, _ = seller
    listing = worked_example(account)
    html = detail_html(client, listing.product, lang="ar")
    assert 'dir="rtl"' in html
    assert "9.24" in card(html, listing)


# --- Fix round 1: honest upper bounds, missing cost, self-ship ---------------------------


def incomplete_listing(account):
    """A noon listing with a cost but no noon fee table: fees_incomplete."""
    product = make_product(account)
    make_cost(product, purchase="40")
    return make_listing(product, channel_code="noon", price="99")


def test_incomplete_card_shows_upper_bounds(seller):
    client, account, _ = seller
    listing = incomplete_listing(account)
    html = card(detail_html(client, listing.product), listing)
    assert html.count("at most") == 3  # profit, margin and ROI
    assert "before unknown fees" in html
    assert "is-upper" in html  # the profit row is muted
    assert "split-bar" not in html  # no "complete" picture of the price


def test_complete_card_has_no_upper_bound(seller):
    client, account, _ = seller
    listing = worked_example(account)
    html = card(detail_html(client, listing.product), listing)
    assert "at most" not in html
    assert "is-upper" not in html
    assert "split-bar" in html


def test_no_cost_is_not_profitable(seller):
    client, account, _ = seller
    product = make_product(account)
    make_schedule()
    listing = make_listing(product, price="99")
    html = card(detail_html(client, product), listing)
    assert "Cost missing" in html
    assert "Profitable" not in html
    assert "badge-ok" not in html
    assert "text-ok" not in html  # tiles are muted, not green
    assert "at most" in html
    assert "before the missing product cost" in html


def test_target_result_notes_missing_cost(seller):
    client, account, _ = seller
    product = make_product(account)
    make_schedule()
    listing = make_listing(product, price="99")
    response = client.post(target_url(listing), {"kind": "margin_pct", "value": "20"}, **HX)
    assert "No product cost entered, so this price ignores it." in response.content.decode()


def test_target_result_without_note_when_cost_known(seller):
    client, account, _ = seller
    listing = worked_example(account)
    response = client.post(target_url(listing), {"kind": "margin_pct", "value": "20"}, **HX)
    html = response.content.decode()
    assert "No product cost entered" not in html
    assert "Some fees are unknown" not in html


def test_self_ship_fulfilment_says_not_charged(seller):
    client, account, _ = seller
    product = make_product(account)
    make_cost(product, purchase="40")
    make_schedule()  # referral only, no size bands: self-ship pays no fulfilment fee
    listing = make_listing(product, price="99")
    html = card(detail_html(client, product), listing)
    row = html.split("Fulfilment fee · Self-ship")[1].split('<div class="waterfall-row')[0]
    assert "Not charged: you ship it yourself" in row
    assert "verified on" not in row  # it is not a fee-table value
    assert waterfall_rows(html)["Fulfilment fee · Self-ship"] == "0.00"
    assert "Fees unknown" not in html
    assert "Some fees are unknown" not in html


@pytest.mark.parametrize("value", ["abc", "-5"])
def test_target_margin_error_talks_about_margins(seller, value):
    client, account, _ = seller
    listing = worked_example(account)
    response = client.post(target_url(listing), {"kind": "margin_pct", "value": value}, **HX)
    html = response.content.decode()
    assert "Enter a margin like 20" in html
    assert "Enter an amount like 99.50" not in html


def test_target_negative_profit_is_refused(seller):
    client, account, _ = seller
    listing = worked_example(account)
    response = client.post(target_url(listing), {"kind": "profit_sar", "value": "-5"}, **HX)
    html = response.content.decode()
    assert "Enter an amount like 99.50" in html
    assert 'aria-invalid="true"' in html


DEFAULT_RATE_NOTE = ("We don't have a fee for this category on this fulfilment type, so the "
                     "channel's default rate is used.")


def test_category_default_note_on_card(seller):
    """Fix round (Task 11): a category without its own row for this fulfilment method
    falls back to the channel default, and the card says so (the status is unchanged)."""
    client, account, _ = seller
    make_schedule(referral_pct=Decimal("0.10"))
    make_schedule(category_code="laptops", fulfilment_method="fba", referral_pct=Decimal("0.06"))
    product = make_product(account, category_code="laptops")
    make_cost(product, purchase="40")
    listing = make_listing(product, price="99")  # self-ship: no "laptops" row for that
    html = card(detail_html(client, product), listing)
    assert DEFAULT_RATE_NOTE in html.replace("&#x27;", "'")


def test_no_category_default_note_when_the_category_has_a_row(seller):
    client, account, _ = seller
    listing = worked_example(account, category_code="")
    html = card(detail_html(client, listing.product), listing)
    assert "default rate is used" not in html


def test_physical_shop_fees_say_not_charged(seller):
    """A physical shop's zero fees are not a fee-table value: "Not charged", no date."""
    client, account, _ = seller
    product = make_product(account)
    make_cost(product, purchase="40")
    make_schedule(channel_code="physical", referral_pct=Decimal("0"), source_url="")
    listing = make_listing(product, channel_code="physical", price="99")
    html = card(detail_html(client, product), listing)
    row = html.split("Referral fee")[1].split('<div class="waterfall-row')[0]
    assert "Not charged" in row
    assert "fee table" not in html  # no fee row claims a verified table value
    assert "Fixed fee" not in html  # a zero fee that is not charged is not listed
    assert "Fees unknown" not in html


# --- Honest "fees verified on" note (Plan 2, Task 3) -------------------------------------


def test_physical_card_note_has_no_verified_date(seller):
    """A physical shop has no table fee, so the note must not claim a verified date."""
    client, account, _ = seller
    product = make_product(account)
    make_cost(product, purchase="40")
    make_schedule(channel_code="physical", referral_pct=Decimal("0"), source_url="")
    listing = make_listing(product, channel_code="physical", price="99")
    html = card(detail_html(client, product), listing)
    assert "fees verified on" not in html
    assert "Estimate" in html


def test_other_channel_all_seller_fees_note_has_no_verified_date(seller):
    """The "other" channel with every fee typed by the seller: nothing came from a table."""
    from catalog.models import AccountFeeOverride
    from tests.factories import channel

    client, account, _ = seller
    product = make_product(account)
    make_cost(product, purchase="40")
    make_schedule(channel_code="other", referral_pct=None, payment_pct=None, complete=False)
    AccountFeeOverride.objects.create(
        account=account, channel=channel("other"), category_code="",
        referral_pct=Decimal("0.10"), payment_pct=Decimal("0.02"), fixed_fee=Decimal("1"))
    listing = make_listing(product, channel_code="other", price="99")
    html = card(detail_html(client, product), listing)
    assert "fees verified on" not in html
    assert "entered by seller" in html


def test_table_fee_card_keeps_verified_date(seller):
    client, account, _ = seller
    listing = worked_example(account)
    html = card(detail_html(client, listing.product), listing)
    assert "Estimate · fees verified on <bdi>1 Nov 2026</bdi>" in html
