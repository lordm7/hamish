"""Task 10: the seller dashboard (summary tiles + one row per listing, worst margin first).

The test shop is NOT VAT-registered and its fee table is referral 15%, payment 0, so for a
price P the fees cost 15% x 1.15 = 17.25% of P (VAT on fees is not reclaimable) and
profit = 0.8275 x P - cost. With P = 100:

    sku     cost   channel     profit   margin   status
    OK        20   amazon_sa    62.75   62.75%   ok
    THIN      78   amazon_sa     4.75    4.75%   thin    (account threshold 10%)
    LOSS      90   amazon_sa    -7.25   -7.25%   loss
    NOCOST     -   amazon_sa   <=82.75 <=82.75%  nocost  (no product cost entered)
    UNKNOWN   20   salla       <=80.00 <=80.00%  unknown (salla has no fee table here)
"""

import re
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import translation

from catalog.services import dashboard_rows, dashboard_summary
from tests.factories import make_cost, make_listing, make_product, make_schedule

pytestmark = pytest.mark.django_db

HX = {"HTTP_HX_REQUEST": "true"}



@pytest.fixture
def seller(client, two_accounts):
    """A logged-in client for seller A. Returns (client, account A, account B)."""
    account_a, account_b = two_accounts
    client.force_login(account_a.memberships.get().user)
    return client, account_a, account_b


@pytest.fixture
def fees(db):
    """Complete fee tables for amazon_sa and noon (referral 15%, payment 0)."""
    make_schedule("amazon_sa")
    make_schedule("noon")


def add(account, sku, cost=None, price="100", channel_code="amazon_sa", name_en=None,
        name_ar=""):
    """One product with one listing (and a cost unless cost is None). Returns the listing."""
    product = make_product(account, sku=sku, name_en=name_en or f"Product {sku}",
                           name_ar=name_ar)
    if cost is not None:
        make_cost(product, purchase=cost)
    return make_listing(product, channel_code=channel_code, price=price)


def five_statuses(account):
    """The five rows of the module docstring table."""
    add(account, "OK", cost="20")
    add(account, "THIN", cost="78")
    add(account, "LOSS", cost="90")
    add(account, "NOCOST")
    add(account, "UNKNOWN", cost="20", channel_code="salla")


def skus(rows):
    return [row.listing.product.sku for row in rows]


def dashboard_url(lang="en", query=""):
    # override(): reverse() uses the active language, which an earlier /ar/ request
    # in the same thread may have left behind.
    with translation.override(lang):
        url = reverse("dashboard")
    return f"{url}?{query}" if query else url


def table_rows(html):
    """The <tr> elements of the dashboard table body (none when there is no table)."""
    if "<tbody" not in html:
        return []
    body = html[html.index("<tbody"):html.index("</tbody>")]
    return re.findall(r"<tr\b.*?</tr>", body, flags=re.S)


def channel_options(html):
    """The channel codes offered in the channel filter."""
    start = html.index('name="channel"')
    select = html[start:html.index("</select>", start)]
    return set(re.findall(r'<option value="([a-z_]+)"', select))


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


# --- The brief's tests (adjusted by the rulings) ----------------------------------------


def test_status_classification(two_accounts, fees):
    account, _ = two_accounts
    five_statuses(account)
    statuses = {row.listing.product.sku: row.status for row in dashboard_rows(account)}
    assert statuses == {
        "OK": "ok", "THIN": "thin", "LOSS": "loss", "NOCOST": "nocost", "UNKNOWN": "unknown",
    }


def test_status_matches_the_product_card_precedence(two_accounts, fees):
    """A loss stays a loss even with unknown fees or no cost (they only lower profit)."""
    account, _ = two_accounts
    add(account, "LOSS-UNKNOWN", cost="150", channel_code="salla")  # 100 - 150 < 0
    add(account, "ZERO-PRICE", price="0")  # no revenue at all: profit 0, margin None
    statuses = {row.listing.product.sku: row.status for row in dashboard_rows(account)}
    assert statuses["LOSS-UNKNOWN"] == "loss"
    # Margin None counts as thin, exactly like web.breakdown.profit_status on the cards.
    assert statuses["ZERO-PRICE"] == "thin"


def test_sorted_worst_first(two_accounts, fees):
    account, _ = two_accounts
    five_statuses(account)
    add(account, "FREE", price="0", cost="5")  # no revenue -> margin None -> last
    rows = dashboard_rows(account)
    assert skus(rows) == ["LOSS", "THIN", "OK", "UNKNOWN", "NOCOST", "FREE"]
    assert rows[-1].breakdown.margin_pct is None


def test_equal_margins_tie_break_by_name_then_id(two_accounts, fees):
    account, _ = two_accounts
    add(account, "B", cost="20", name_en="Bravo")
    add(account, "A", cost="20", name_en="Alpha")
    first = add(account, "C1", cost="20", name_en="Charlie")
    second = add(account, "C2", cost="20", name_en="Charlie")
    rows = dashboard_rows(account)
    assert skus(rows) == ["A", "B", "C1", "C2"]
    assert first.pk < second.pk


def test_sort_by_profit_and_by_name(two_accounts, fees):
    account, _ = two_accounts
    add(account, "CHEAP", price="50", cost="10", name_en="Zebra")   # profit 31.38
    add(account, "DEAR", price="300", cost="200", name_en="Apple")  # profit 48.25
    add(account, "LOSS", cost="90", name_en="Mango")                # profit -7.25
    assert skus(dashboard_rows(account, sort="profit")) == ["LOSS", "CHEAP", "DEAR"]
    assert skus(dashboard_rows(account, sort="name")) == ["DEAR", "LOSS", "CHEAP"]


def test_filter_by_channel_and_status(two_accounts, fees):
    account, _ = two_accounts
    five_statuses(account)
    add(account, "NOON-LOSS", cost="95", channel_code="noon")
    assert skus(dashboard_rows(account, channel_code="noon")) == ["NOON-LOSS"]
    assert set(skus(dashboard_rows(account, status="loss"))) == {"LOSS", "NOON-LOSS"}
    assert skus(dashboard_rows(account, channel_code="amazon_sa", status="loss")) == ["LOSS"]
    assert skus(dashboard_rows(account, channel_code="salla", status="ok")) == []


@pytest.mark.parametrize(("status", "expected"), [
    ("loss", ["LOSS"]), ("thin", ["THIN"]), ("nocost", ["NOCOST"]),
    ("unknown", ["UNKNOWN"]), ("ok", ["OK"]),
])
def test_filter_by_each_status(two_accounts, fees, status, expected):
    account, _ = two_accounts
    five_statuses(account)
    assert skus(dashboard_rows(account, status=status)) == expected


def test_summary_counts_and_average(two_accounts, fees):
    account, _ = two_accounts
    five_statuses(account)
    make_listing(make_product(account, sku="SECOND-CH"), channel_code="noon", price="100")
    summary = dashboard_summary(dashboard_rows(account))
    assert summary["products"] == 6
    assert summary["listings"] == 6
    assert summary["loss"] == 1
    assert summary["thin"] == 1
    # Only rows with complete data count: OK 62.75, THIN 4.75, LOSS -7.25.
    # (NOCOST, UNKNOWN and the cost-less noon listing are upper bounds, left out.)
    assert summary["average_margin"] == Decimal("20.08")
    assert summary["average_count"] == 3
    assert summary["excluded"] == 3


def test_incomplete_row_does_not_change_the_average(two_accounts, fees):
    account, _ = two_accounts
    add(account, "OK", cost="20")
    add(account, "THIN", cost="78")
    before = dashboard_summary(dashboard_rows(account))["average_margin"]
    add(account, "UNKNOWN", cost="20", channel_code="salla")  # upper bound 80%
    add(account, "NOCOST")                                    # upper bound 82.75%
    after = dashboard_summary(dashboard_rows(account))
    assert after["average_margin"] == before == Decimal("33.75")
    assert after["excluded"] == 2


def test_summary_of_no_rows():
    summary = dashboard_summary([])
    assert summary["listings"] == 0
    assert summary["average_margin"] is None


def test_dashboard_only_shows_own_account(seller, fees):
    client, account_a, account_b = seller
    add(account_a, "MINE", cost="20", name_en="My kettle")
    add(account_b, "THEIRS", cost="20", name_en="Their secret lamp", channel_code="noon")
    assert skus(dashboard_rows(account_a)) == ["MINE"]
    html = client.get(dashboard_url()).content.decode()
    assert "My kettle" in html
    assert "Their secret lamp" not in html
    # B's channel (noon) is not one of A's filter options...
    assert channel_options(html) == {"amazon_sa"}
    # ...and asking for it anyway is ignored (A sees all of A's rows, none of B's).
    html = client.get(dashboard_url(query="channel=noon")).content.decode()
    assert "Their secret lamp" not in html
    assert "My kettle" in html


def test_empty_state(seller):
    client, _, _ = seller
    response = client.get(dashboard_url())
    assert response.status_code == 200
    html = response.content.decode()
    assert "Add your first product" in html
    assert reverse("product_create") in html
    assert "<table" not in html


# --- Ruling tests ---------------------------------------------------------------------


def test_dashboard_requires_login(client):
    response = client.get(dashboard_url())
    assert response.status_code == 302
    assert reverse("account_login") in response["Location"]


def test_products_without_listings_hint(seller):
    client, account, _ = seller
    make_product(account, sku="LONELY")
    html = client.get(dashboard_url()).content.decode()
    assert "Add the channels you sell on" in html
    assert reverse("product_list") in html
    assert "Add your first product" not in html


def test_filters_matching_nothing(seller, fees):
    client, account, _ = seller
    add(account, "OK", cost="20")
    html = client.get(dashboard_url(query="status=loss")).content.decode()
    assert "No listings match these filters" in html
    assert "Clear filters" in html
    assert table_rows(html) == []
    # The summary still describes the whole shop, not the filtered view.
    assert "62.75%" in html  # the average margin tile


def test_page_shows_summary_tiles_and_rows(seller, fees):
    client, account, _ = seller
    five_statuses(account)
    html = client.get(dashboard_url()).content.decode()
    page = text(html)
    assert "Losing money" in page
    assert "Thin margin" in page
    assert "Average margin" in page
    assert "3 listings with complete data" in page
    assert "2 listings not counted: fees or cost unknown" in page
    # The products tile counts products that have a listing, and says so.
    make_product(account, sku="UNLISTED")
    page = text(client.get(dashboard_url()).content.decode())
    assert "across 5 products" in page
    assert len(table_rows(html)) == 5
    assert "estimate-note" in html


def test_rows_show_name_channel_price_profit_margin_and_badge(seller, fees):
    client, account, _ = seller
    listing = add(account, "OK", cost="20", name_en="Kettle", name_ar="غلاية")
    html = client.get(dashboard_url()).content.decode()
    (row,) = table_rows(html)
    assert "Kettle" in row
    assert "Amazon" in row
    assert "100.00" in row
    assert "62.75" in row
    assert "badge-ok" in row
    assert reverse("product_detail", args=[listing.product.pk]) in row
    # Arabic page: the Arabic product name.
    ar_html = client.get(dashboard_url("ar")).content.decode()
    (ar_row,) = table_rows(ar_html)
    assert "غلاية" in ar_row


def test_upper_bound_rows_say_at_most_and_are_muted(seller, fees):
    client, account, _ = seller
    add(account, "NOCOST")
    add(account, "UNKNOWN", cost="20", channel_code="salla")
    html = client.get(dashboard_url()).content.decode()
    rows = table_rows(html)
    assert len(rows) == 2
    for row in rows:
        assert text(row).count("at most") == 2  # profit and margin
        assert "badge-ok" not in row
        assert "text-ok" not in row
    assert "Cost missing" in html
    assert "Fees unknown" in html


def test_htmx_request_gets_only_the_table(seller, fees):
    client, account, _ = seller
    five_statuses(account)
    response = client.get(dashboard_url(query="status=loss"), **HX)
    html = response.content.decode()
    assert response.status_code == 200
    assert "<html" not in html
    assert 'id="dashboard-table"' in html
    assert [text(r) for r in table_rows(html) if "Product LOSS" in r]
    assert len(table_rows(html)) == 1


def test_full_page_get_with_the_same_query_renders_the_same_state(seller, fees):
    client, account, _ = seller
    five_statuses(account)
    add(account, "NOON-LOSS", cost="95", channel_code="noon")
    query = "channel=noon&status=loss&sort=name"
    full = client.get(dashboard_url(query=query)).content.decode()
    partial = client.get(dashboard_url(query=query), **HX).content.decode()
    assert "<html" in full
    assert [text(r) for r in table_rows(full)] == [text(r) for r in table_rows(partial)]
    assert len(table_rows(full)) == 1
    # The filter controls show the chosen values.
    assert re.search(r'<option value="noon"\s+selected', full)
    assert re.search(r'<option value="loss"\s+selected', full)


def test_filter_form_pushes_the_url(seller, fees):
    client, account, _ = seller
    add(account, "OK", cost="20")
    html = client.get(dashboard_url()).content.decode()
    assert 'hx-push-url="true"' in html
    assert 'hx-target="#dashboard-table"' in html


def test_channel_filter_lists_only_channels_in_use(seller, fees):
    client, account, _ = seller
    add(account, "A", cost="20")
    add(account, "N", cost="20", channel_code="noon")
    html = client.get(dashboard_url()).content.decode()
    assert channel_options(html) == {"amazon_sa", "noon"}


def test_invalid_filter_values_are_ignored(seller, fees):
    client, account, _ = seller
    five_statuses(account)
    response = client.get(dashboard_url(query="channel=nope&status=great&sort=<x>"))
    assert response.status_code == 200
    rows = table_rows(response.content.decode())
    assert len(rows) == 5
    assert "Product LOSS" in rows[0]  # default sort: worst margin first
    hx = client.get(dashboard_url(query="channel=nope&status=great&sort=<x>"), **HX)
    assert hx.status_code == 200
    assert len(table_rows(hx.content.decode())) == 5


def test_sort_links_keep_the_filters(seller, fees):
    client, account, _ = seller
    add(account, "N", cost="20", channel_code="noon")
    html = client.get(dashboard_url(query="channel=noon")).content.decode()
    assert "channel=noon&amp;sort=profit" in html
    assert "channel=noon&amp;sort=name" in html


def test_query_count_is_bounded(seller, fees, django_assert_max_num_queries):
    """Each listing is resolved once: 4 fee queries each (schedule, size bands, override,
    actuals) + 6 for the page (session, user, account, store connection, listings, costs)
    + 4 for the nav bell (fixed) + 1 for the market offers (fixed) + 1 for the sidebar's
    Salla status (fixed) + 1 for which channels name categories (cached, fixed) = 53
    for 10."""
    client, account, _ = seller
    for n in range(10):
        add(account, f"SKU-{n}", cost=str(10 + n), channel_code="noon" if n % 2 else "amazon_sa")
    with django_assert_max_num_queries(53):
        response = client.get(dashboard_url())
    assert len(table_rows(response.content.decode())) == 10


def test_vary_on_hx_request(seller, fees):
    """Full page and table share one URL, so caches must key on HX-Request."""
    client, account, _ = seller
    add(account, "OK", cost="20")
    full = client.get(dashboard_url())
    partial = client.get(dashboard_url(), **HX)
    for response in (full, partial):
        assert "HX-Request" in response["Vary"]
    # The empty state too.
    product_page = client.get(reverse("cost_create", args=[make_product(account).pk]), **HX)
    assert "HX-Request" in product_page["Vary"]


# --- Market verdict column and filter ----------------------------------------------------


def add_confirmed_offer(listing, price):
    from django.utils import timezone

    from market.models import CompetitorOffer

    return CompetitorOffer.objects.create(
        account=listing.account, product=listing.product, url=f"https://x.example/{listing.pk}",
        domain="x.example", platform="noon", status="confirmed",
        latest_price=Decimal(price), last_seen=timezone.now(),
    )


def market_dashboard(seller, fees):
    """OK (price 100) has a competitor at 120, so it is the best price; NOCOST has no offer."""
    client, account, _ = seller
    cheap = add(account, "OK", cost="20")
    add_confirmed_offer(cheap, "120")  # we are the best price
    add(account, "NOCOST")
    return client


def test_dashboard_shows_market_badge(seller, fees):
    client = market_dashboard(seller, fees)
    rows = table_rows(client.get(dashboard_url()).content.decode())
    ok_row = next(r for r in rows if "Product OK" in r)
    nodata_row = next(r for r in rows if "Product NOCOST" in r)
    assert "Best price" in ok_row
    assert "—" in nodata_row and "No market data" in nodata_row


def test_dashboard_filters_by_cheaper_market(seller, fees):
    """A competitor at 80 vs our 100 (profit stays high): only that row is kept."""
    client, account, _ = seller
    add_confirmed_offer(add(account, "OK", cost="20"), "80")
    add(account, "NOCOST")
    rows = table_rows(client.get(dashboard_url(query="market=cheaper")).content.decode())
    assert len(rows) == 1 and "Product OK" in rows[0] and "Cheaper competitor" in rows[0]


def test_dashboard_filters_by_market(seller, fees):
    client = market_dashboard(seller, fees)
    best = table_rows(client.get(dashboard_url(query="market=best")).content.decode())
    assert len(best) == 1 and "Product OK" in best[0]
    nodata = table_rows(client.get(dashboard_url(query="market=nodata")).content.decode())
    assert len(nodata) == 1 and "Product NOCOST" in nodata[0]


def test_unknown_market_filter_ignored(seller, fees):
    client = market_dashboard(seller, fees)
    html = client.get(dashboard_url(query="market=bogus")).content.decode()
    assert len(table_rows(html)) == 2


def test_market_filter_kept_in_sort_links(seller, fees):
    client = market_dashboard(seller, fees)
    html = client.get(dashboard_url(query="market=best")).content.decode()
    assert "market=best&amp;sort=name" in html


def test_dashboard_shows_charts_for_the_whole_shop(seller, fees):
    """The charts ignore the filters, like the summary cards."""
    client, account, _ = seller
    five_statuses(account)
    html = client.get(dashboard_url(query="status=loss")).content.decode()
    assert "Average margin by channel" in html
    assert "Profitable listings" in html
    assert 'class="gauge-arcs"' in html
    # Phones get the same rows as cards.
    assert html.count('class="row-card"') == len(table_rows(html))


def test_dashboard_charts_in_arabic(seller, fees):
    client, account, _ = seller
    five_statuses(account)
    html = client.get(dashboard_url(lang="ar")).content.decode()
    assert "متوسط الهامش حسب القناة" in html
    assert "العروض المربحة" in html
