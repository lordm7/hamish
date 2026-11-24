"""Task 11: the public beginner profit calculator (no login, saves nothing).

The worked example once more, typed into the public form: buy 40, shipping 5,
customs 3, packaging 2, Amazon.sa in a 15% referral category, marketplace fulfilment
fee 12, price 99, VAT-registered -> profit 9.24, margin 10.73%; target 20% -> 113.62.
Not VAT-registered, the same inputs give 18.12 (no output VAT, but VAT on the fees).
"""

import re
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse

from accounts.models import Account
from catalog.models import AccountFeeOverride, Listing, Product, ProductCost
from tests.factories import channel, make_schedule

pytestmark = pytest.mark.django_db

HX = {"HTTP_HX_REQUEST": "true"}
NEUTRAL = "Fill in price and cost to see your profit"
CTA = "Create a free account to track all your products"



@pytest.fixture
def fees():
    """Amazon.sa: a 15% "apparel" category and a 10% channel default; noon: one category."""
    make_schedule(referral_pct=Decimal("0.10"))
    make_schedule(category_code="apparel", category_name_en="Apparel",
                  category_name_ar="ملابس", referral_pct=Decimal("0.15"))
    make_schedule(channel_code="noon", referral_pct=Decimal("0.12"))
    make_schedule(channel_code="noon", category_code="fragrance",
                  category_name_en="Fragrance", referral_pct=Decimal("0.14"))
    make_schedule(channel_code="physical", referral_pct=Decimal("0"), source_url="")


def url(lang="en"):
    return f"/{lang}/calculator/"


def worked_example(**changes):
    """The POST data of the worked example; `changes` replaces or adds fields."""
    data = {
        "purchase": "40",
        "currency": "SAR",
        "fx_rate": "",
        "inbound_shipping": "5",
        "customs": "3",
        "packaging": "2",
        "channel": "amazon_sa",
        "category_channel": "amazon_sa",
        "category": "apparel",
        "fulfilment": "marketplace",
        "fulfilment_fee": "12",
        "price": "99",
        "vat_registered": "on",
        "own_shipping": "",
        "ad_cost_per_unit": "",
        "return_rate_pct": "",
        "cost_per_return": "",
        "target_margin": "",
    }
    data.update(changes)
    return {key: value for key, value in data.items() if value is not None}


def text(html):
    """The page text without tags, whitespace squeezed."""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def waterfall(html):
    """{row label: amount} of the waterfall rows in `html` ("not counted" if unknown).

    Same reading as tests/web/test_breakdown_view.py; negatives use a real minus sign.
    """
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


def row_counts():
    """Rows per model. Seller-owned models refuse unscoped queries; the base manager
    counts every account's rows, which is what "nothing was saved" needs."""
    User = get_user_model()
    return {model.__name__: model._base_manager.count()
            for model in (Product, ProductCost, Listing, Account, User)}


# --- The brief's tests ------------------------------------------------------------------


def test_calculator_anonymous_ok(client, fees):
    response = client.get(url())
    assert response.status_code == 200
    html = response.content.decode()
    assert 'data-layout="hamish-base"' in html
    assert 'name="purchase"' in html and 'name="price"' in html
    assert "csrfmiddlewaretoken" in html
    assert CTA in html
    assert reverse("account_signup") in html
    # Nothing to show yet: the neutral state, not a made-up number.
    assert NEUTRAL in html


def test_calculator_worked_example(client, fees):
    response = client.post(url(), worked_example())
    assert response.status_code == 200
    html = response.content.decode()
    assert "9.24" in html
    assert "10.73" in html
    assert "Profitable" in html  # 10.73% is above the default 10% "thin" line
    rows = waterfall(html)
    assert rows["Referral fee"] == "−14.85"
    assert rows["Fulfilment fee · FBA"] == "−12.00"
    assert rows["Product cost (landed)"] == "−50.00"


def test_calculator_with_target_shows_price(client, fees):
    html = client.post(url(), worked_example(target_margin="20")).content.decode()
    assert "113.62" in html
    assert "to reach" in text(html) and "20% margin" in text(html)
    # Compared with the price the seller typed: 113.62 - 99.00.
    assert "+14.62" in html


def test_calculator_invalid_input_shows_field_errors(client, fees):
    response = client.post(url(), worked_example(price="abc", purchase=""))
    assert response.status_code == 200
    html = response.content.decode()
    assert "Enter an amount like 99.50" in html
    assert "This field is required." in html
    assert "9.24" not in html
    assert NEUTRAL in html  # the result area stays neutral


def test_calculator_creates_no_rows(client, fees):
    before = row_counts()
    client.get(url())
    client.post(url(), worked_example())
    client.post(url(), worked_example(target_margin="20"), **HX)
    client.post(url(), worked_example(price="abc"), **HX)
    assert row_counts() == before


# --- Live results (HTMX) ----------------------------------------------------------------


def test_form_posts_live_to_the_result_region_only(client, fees):
    html = client.get(url()).content.decode()
    form = re.search(r"<form[^>]*hx-post[^>]*>", html).group(0)
    assert 'hx-trigger="input changed delay:400ms, change"' in form
    assert 'hx-target="#calc-result"' in form
    assert f'hx-post="{reverse("calculator")}"' in form
    assert 'id="calc-result"' in html


def test_htmx_post_returns_only_the_result(client, fees):
    response = client.post(url(), worked_example(), **HX)
    assert response.status_code == 200
    html = response.content.decode()
    assert 'data-layout="hamish-base"' not in html  # a partial, not the page
    assert 'name="purchase"' not in html  # the form is not re-rendered while typing
    assert "9.24" in html
    assert "HX-Request" in response["Vary"]


def test_htmx_invalid_input_shows_neutral_state_without_errors(client, fees):
    response = client.post(url(), worked_example(price="abc"), **HX)
    assert response.status_code == 200
    html = response.content.decode()
    assert NEUTRAL in html
    assert "Enter an amount like 99.50" not in html  # errors show on submit, in the form
    assert "waterfall-row" not in html  # no stale or wrong number


def test_htmx_blank_form_shows_neutral_state(client, fees):
    html = client.post(url(), worked_example(price="", purchase=""), **HX).content.decode()
    assert NEUTRAL in html
    assert "waterfall-row" not in html


def test_live_target_result_does_not_steal_focus(client, fees):
    """htmx focuses [autofocus] after a swap; while typing that would move the caret."""
    html = client.post(url(), worked_example(target_margin="20"), **HX).content.decode()
    assert "113.62" in html
    assert "autofocus" not in html


def test_plain_post_shows_full_page_with_result(client, fees):
    html = client.post(url(), worked_example()).content.decode()
    assert 'data-layout="hamish-base"' in html
    assert 'name="purchase"' in html and 'value="40"' in html  # the form keeps the input
    assert "9.24" in html


# --- Honest figures ---------------------------------------------------------------------


def test_marketplace_fulfilment_without_fee_is_unknown_upper_bound(client, fees):
    html = client.post(url(), worked_example(fulfilment_fee="")).content.decode()
    rows = waterfall(html)
    assert rows["Fulfilment fee · FBA"] == "not counted"
    assert "Fees unknown" in html
    assert "Profitable" not in html
    assert "at most" in html
    assert "split-bar" not in html  # no complete-looking picture of an incomplete result
    assert "Some fees are unknown" in html
    # 9.24 + the unknown 12.00 fee = 21.24 is only a ceiling.
    assert "21.24" in html


def test_upper_bound_target_says_at_least(client, fees):
    data = worked_example(fulfilment_fee="", target_margin="20")
    html = client.post(url(), data).content.decode()
    result = html[html.index("target-result"):]
    assert "at least" in result
    assert "probably higher" in result


def test_self_ship_has_no_fulfilment_fee(client, fees):
    data = worked_example(fulfilment="self", fulfilment_fee="12")
    html = client.post(url(), data).content.decode()
    rows = waterfall(html)
    assert rows["Fulfilment fee · Self-ship"] == "0.00"
    assert "Not charged: you ship it yourself" in html
    assert "21.24" in html  # the typed fee is ignored for self-ship


def test_result_shows_sources_and_verified_date(client, fees):
    html = client.post(url(), worked_example()).content.decode()
    assert "fee table (verified on" in html
    assert "entered by seller" in html
    assert "Estimate · fees verified on" in text(html)


def test_not_registered_is_the_default_and_changes_the_result(client, fees):
    html = client.get(url()).content.decode()
    checkbox = re.search(r'<input[^>]*name="vat_registered"[^>]*>', html).group(0)
    assert "checked" not in checkbox
    assert "375,000" in html  # the help text explains the registration threshold
    result = client.post(url(), worked_example(vat_registered=None)).content.decode()
    assert "18.12" in result
    assert "VAT on fees (not reclaimable)" in result


def test_more_costs_count_and_open_the_panel(client, fees):
    html = client.post(url(), worked_example(
        ad_cost_per_unit="5", return_rate_pct="8", cost_per_return="25",
    )).content.decode()
    assert "2.24" in html  # 9.24 - 5 ads - 8% x 25 returns
    assert re.search(r"<details[^>]*open", html)


def test_own_shipping_is_a_deduction(client, fees):
    html = client.post(url(), worked_example(own_shipping="4")).content.decode()
    assert waterfall(html)["Your shipping"] == "−4.00"
    assert "5.24" in html


def test_return_rate_over_100_is_an_error(client, fees):
    html = client.post(url(), worked_example(return_rate_pct="101")).content.decode()
    assert "The return rate cannot be more than 100%." in html
    assert re.search(r"<details[^>]*open", html)  # the error is visible, not collapsed


def test_price_must_be_above_zero(client, fees):
    html = client.post(url(), worked_example(price="0")).content.decode()
    assert "Enter a price above zero." in html


def test_target_margin_error_talks_about_margins(client, fees):
    html = client.post(url(), worked_example(target_margin="lots")).content.decode()
    assert "Enter a margin like 20" in html


def test_arabic_digits_are_understood(client, fees):
    html = client.post(url(), worked_example(purchase="٤٠", price="٩٩")).content.decode()
    assert "9.24" in html


# --- Currency ---------------------------------------------------------------------------


def test_foreign_currency_needs_a_rate(client, fees):
    html = client.post(url(), worked_example(currency="USD", fx_rate="")).content.decode()
    assert "Enter the exchange rate to SAR: how many riyals one USD costs." in html


def test_foreign_currency_is_converted(client, fees):
    # All four cost parts in USD at a rate of 2:
    # 20 + 2.5 + 1.5 + 1 = 25 USD x 2 = 50 SAR, the same landed cost as the example.
    html = client.post(url(), worked_example(
        currency="USD", fx_rate="2", purchase="20", inbound_shipping="2.5", customs="1.5",
        packaging="1",
    )).content.decode()
    assert "9.24" in html


def test_sar_ignores_the_rate_box(client, fees):
    html = client.post(url(), worked_example(fx_rate="nonsense")).content.decode()
    assert "Enter a rate like 3.75" not in html
    assert "9.24" in html


# --- Channels and categories ------------------------------------------------------------


@pytest.mark.real_fees  # uses the researched tables (loaded once per session)
def test_channels_exclude_other_and_include_physical(client):
    html = client.get(url()).content.decode()
    select = re.search(r'<select[^>]*name="channel".*?</select>', html, re.S).group(0)
    values = re.findall(r'value="([^"]+)"', select)
    assert "other" not in values
    for code in ("amazon_sa", "noon", "salla", "zid", "shopify", "physical"):
        assert code in values


def test_physical_shop_has_no_fees(client, fees):
    html = client.post(url(), worked_example(
        channel="physical", category_channel="physical", category="",
    )).content.decode()
    rows = waterfall(html)
    assert rows["Referral fee"] == "0.00"
    # 99 - 12.91 VAT - 50 cost = 36.09
    assert "36.09" in html


def test_categories_come_from_the_selected_channel(client, fees):
    html = client.get(url()).content.decode()
    category = re.search(r'<select[^>]*name="category".*?</select>', html, re.S).group(0)
    assert 'value="apparel"' in category
    assert 'value="fragrance"' not in category  # a noon category


def test_categories_in_the_active_language(client, fees):
    html = client.get(url("ar")).content.decode()
    assert "ملابس" in html


def test_changing_channel_swaps_the_categories_and_still_calculates(client, fees):
    """The live post after a channel change: the old category is reset to the channel
    default, the result is calculated, and the category block comes back out of band."""
    response = client.post(url(), worked_example(channel="noon", category="apparel"), **HX)
    html = response.content.decode()
    assert "Select a valid choice" not in html
    assert 'id="calc-channel-fields"' in html and 'hx-swap-oob="true"' in html
    oob = html[html.index('id="calc-channel-fields"'):]
    assert 'value="fragrance"' in oob
    assert 'value="apparel"' not in oob
    assert 'name="category_channel" value="noon"' in oob
    assert "waterfall-row" in html  # calculated with noon's default 12%
    assert waterfall(html)["Fulfilment fee · FBN"] == "−12.00"


def test_unchanged_channel_does_not_swap_the_form(client, fees):
    html = client.post(url(), worked_example(), **HX).content.decode()
    assert 'id="calc-channel-fields"' not in html  # only the summary bar/status come along


def test_category_from_another_channel_is_refused(client, fees):
    html = client.post(url(), worked_example(category="fragrance")).content.decode()
    assert "Select a valid choice" in html


def test_plain_post_after_channel_change_shows_new_categories(client, fees):
    html = client.post(url(), worked_example(channel="noon", category="apparel")).content.decode()
    category = re.search(r'<select[^>]*name="category".*?</select>', html, re.S).group(0)
    assert 'value="fragrance"' in category


# --- Accounts and security --------------------------------------------------------------


def test_logged_in_user_gets_the_public_calculator(client, fees, two_accounts):
    """No redirect, and none of the seller's data: not their VAT status, not their
    fee overrides. The worked example gives 9.24 for everyone."""
    account, _ = two_accounts
    account.vat_registered = False  # the form says registered; the form wins
    account.save()
    AccountFeeOverride.objects.create(account=account, channel=channel("amazon_sa"),
                                      category_code="apparel", referral_pct=Decimal("0.01"))
    client.force_login(account.memberships.get().user)
    assert client.get(url()).status_code == 200
    before = row_counts()
    html = client.post(url(), worked_example()).content.decode()
    assert "9.24" in html
    assert row_counts() == before


def test_csrf_is_enforced(fees):
    client = Client(enforce_csrf_checks=True)
    html = client.get(url()).content.decode()
    token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', html).group(1)
    assert client.post(url(), worked_example()).status_code == 403
    response = client.post(url(), {**worked_example(), "csrfmiddlewaretoken": token})
    assert response.status_code == 200
    assert "9.24" in response.content.decode()


def test_landing_links_to_the_calculator(client):
    html = client.get("/en/").content.decode()
    assert f'href="{reverse("calculator")}"' in html


# --- Fix round 1 ------------------------------------------------------------------------

DEFAULT_RATE_NOTE = ("We don't have a fee for this category on this fulfilment type, so the "
                     "channel's default rate is used.")


def unescape(html):
    return html.replace("&#x27;", "'")


def test_category_without_a_self_ship_row_uses_default_with_a_note(client, fees):
    """noon "laptops" only has an fbp row: self-ship falls back to noon's default 12%,
    and the result says so instead of passing it off as the category's fee."""
    make_schedule(channel_code="noon", category_code="laptops", category_name_en="Laptops",
                  fulfilment_method="fbp", referral_pct=Decimal("0.065"))
    html = client.post(url(), worked_example(
        channel="noon", category_channel="noon", category="laptops", fulfilment="self",
    )).content.decode()
    assert waterfall(html)["Referral fee"] == "\u221211.88"  # 12% of 99, not 6.5%
    assert DEFAULT_RATE_NOTE in unescape(html)


def test_category_with_its_own_row_has_no_default_note(client, fees):
    html = client.post(url(), worked_example()).content.decode()
    assert "default rate is used" not in html


def test_vat_inclusive_costs_are_taken_out_for_a_registered_seller(client, fees):
    """57.50 including 15% VAT is 50.00 for a registered seller: the worked example again."""
    html = client.post(url(), worked_example(
        purchase="57.50", inbound_shipping="", customs="", packaging="",
        costs_include_vat="on",
    )).content.decode()
    assert waterfall(html)["Product cost (landed)"] == "\u221250.00"
    assert "9.24" in html


def test_vat_inclusive_box_is_unchecked_with_help(client, fees):
    html = client.get(url()).content.decode()
    box = re.search(r'<input[^>]*name="costs_include_vat"[^>]*>', html).group(0)
    assert "checked" not in box
    assert "we&#x27;ll take the VAT out" in html or "we'll take the VAT out" in html


def test_mobile_summary_bar_on_the_page(client, fees):
    html = client.get(url()).content.decode()
    bar = html[html.index('id="calc-summary"'):]
    assert 'href="#calc-result"' in bar
    assert NEUTRAL in bar or "Fill in price and cost" in bar


def test_live_response_updates_summary_bar_and_status_out_of_band(client, fees):
    html = client.post(url(), worked_example(), **HX).content.decode()
    bar = html[html.index('id="calc-summary"'):]
    assert 'hx-swap-oob="true"' in bar[:200]
    assert "9.24" in bar and "10.73" in bar and "Profitable" in bar
    status = re.search(r'<[^>]*id="calc-status"[^>]*>(.*?)</', html, re.S)
    assert 'hx-swap-oob="innerHTML"' in status.group(0)
    assert "9.24" in status.group(1)
    assert 'role="status"' not in html  # the persistent live region does the talking


def test_page_has_a_persistent_live_status_outside_the_result(client, fees):
    html = client.get(url()).content.decode()
    status = re.search(r'<[^>]*id="calc-status"[^>]*>', html).group(0)
    assert 'aria-live="polite"' in status
    assert html.index('id="calc-status"') < html.index('id="calc-result"') or \
        html.index('id="calc-status"') > html.index("</aside>")


def test_unknown_fee_summary_says_at_most(client, fees):
    html = client.post(url(), worked_example(fulfilment_fee=""), **HX).content.decode()
    bar = html[html.index('id="calc-summary"'):]
    assert "at most" in bar and "21.24" in bar and "Profitable" not in bar


def test_empty_ads_and_returns_rows_are_hidden(client, fees):
    rows = waterfall(client.post(url(), worked_example()).content.decode())
    assert "Ads per unit sold" not in rows
    assert "Returns allowance" not in rows
    rows = waterfall(client.post(url(), worked_example(ad_cost_per_unit="5")).content.decode())
    assert rows["Ads per unit sold"] == "\u22125.00"


def test_unreadable_hint_only_in_the_live_result(client, fees):
    hint = "to see which"
    assert hint not in client.post(url(), worked_example(price="abc")).content.decode()
    assert hint in client.post(url(), worked_example(price="abc"), **HX).content.decode()


def test_unknown_fee_summary_margin_says_at_most(client, fees):
    """The phone bar's margin is a ceiling too when fees are unknown (21.24 / 86.09)."""
    html = client.post(url(), worked_example(fulfilment_fee=""), **HX).content.decode()
    bar = html[html.index('id="calc-summary"'):]
    bar = bar[:bar.index("See the breakdown")]
    assert "at most 24.67% margin" in text(bar)


def test_known_fee_summary_margin_has_no_at_most(client, fees):
    html = client.post(url(), worked_example(), **HX).content.decode()
    bar = html[html.index('id="calc-summary"'):]
    bar = bar[:bar.index("See the breakdown")]
    assert "at most" not in bar
    assert "10.73% margin" in text(bar)


def test_signed_in_seller_starts_from_their_vat_setting(client, fees):
    """A seller who is VAT-registered in settings does not have to tick the box again."""
    from tests.factories import DEFAULT_PASSWORD, make_account, make_user

    user = make_user()
    account = make_account(user=user)
    account.vat_registered = True
    account.save()
    client.login(email=user.email, password=DEFAULT_PASSWORD)
    html = client.get(url()).content.decode()
    checkbox = re.search(r'<input[^>]*name="vat_registered"[^>]*>', html).group(0)
    assert "checked" in checkbox


def test_visitor_starts_unregistered(client, fees):
    html = client.get(url()).content.decode()
    checkbox = re.search(r'<input[^>]*name="vat_registered"[^>]*>', html).group(0)
    assert "checked" not in checkbox


def test_more_details_stays_closed_on_a_fresh_page(client, fees):
    """Defaults (and a seller's VAT setting) must not open the optional section."""
    from tests.factories import DEFAULT_PASSWORD, make_account, make_user

    html = client.get(url()).content.decode()
    assert not re.search(r'<details class="calc-details"[^>]*open', html)
    user = make_user()
    account = make_account(user=user)
    account.vat_registered = True
    account.save()
    client.login(email=user.email, password=DEFAULT_PASSWORD)
    html = client.get(url()).content.decode()
    assert not re.search(r'<details class="calc-details"[^>]*open', html)
