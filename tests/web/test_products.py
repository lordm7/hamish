"""Products, costs and listings: forms, full-page views and HTMX partial responses."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from catalog.models import Listing, Product, ProductCost
from catalog.services import listing_breakdown
from tests.factories import channel, make_cost, make_listing, make_product, make_schedule
from web.forms import ListingForm, MoneyField, ProductCostForm, ProductForm

pytestmark = pytest.mark.django_db

HX = {"HTTP_HX_REQUEST": "true"}


@pytest.fixture
def seller(client, two_accounts):
    """A logged-in client for seller A. Returns (client, account A, account B)."""
    account_a, account_b = two_accounts
    client.force_login(account_a.memberships.get().user)
    return client, account_a, account_b


def cost_data(**overrides):
    data = {
        "purchase": "40", "inbound_shipping": "", "customs": "", "packaging": "", "other": "",
        "currency": "SAR", "fx_rate_to_sar": "", "effective_from": "2026-01-01",
    }
    data.update(overrides)
    return data


def listing_data(channel_code="amazon_sa", **overrides):
    data = {
        "channel": str(channel(channel_code).pk), "price": "99.00", "fulfilment_method": "",
        "category_code": "", "fulfilment_fee_override": "", "own_shipping": "0",
    }
    data.update(overrides)
    return data


def cost_form(product, **overrides):
    instance = ProductCost(account=product.account, product=product)
    return ProductCostForm(data=cost_data(**overrides), instance=instance)


# --- The brief's tests ------------------------------------------------------------------


def test_create_product_with_cost_and_listing(seller):
    client, account, _ = seller
    response = client.post(reverse("product_create"), {
        "name_ar": "غلاية", "name_en": "Kettle", "sku": "K-1",
    })
    product = Product.objects.for_account(account).get()
    assert response.status_code == 302
    assert response.url == reverse("product_detail", args=[product.pk])

    # Ads and returns are set on the edit page, not in the quick add.
    response = client.post(reverse("product_edit", args=[product.pk]), {
        "name_ar": "غلاية", "name_en": "Kettle", "sku": "K-1",
        "ad_cost_per_unit": "2.50", "return_rate_pct": "5", "cost_per_return": "10",
    })
    assert response.status_code == 302
    product.refresh_from_db()
    assert product.ad_cost_per_unit == Decimal("2.50")

    response = client.post(reverse("cost_create", args=[product.pk]), cost_data())
    assert response.status_code == 302
    cost = product.current_cost
    assert cost.purchase == Decimal("40.00")
    assert cost.account == account

    response = client.post(reverse("listing_create", args=[product.pk]), listing_data())
    assert response.status_code == 302
    listing = Listing.objects.for_account(account).get()
    assert listing.product == product
    assert listing.price == Decimal("99.00")

    detail = client.get(reverse("product_detail", args=[product.pk])).content.decode()
    assert "Kettle" in detail
    assert "Amazon.sa" in detail


def test_money_field_accepts_arabic_digits(two_accounts):
    form = cost_form(make_product(two_accounts[0]), purchase="٤٠")
    assert form.is_valid(), form.errors
    assert form.cleaned_data["purchase"] == Decimal("40.00")


def test_money_field_accepts_thousands(two_accounts):
    form = cost_form(make_product(two_accounts[0]), purchase="1,234.50")
    assert form.is_valid(), form.errors
    assert form.cleaned_data["purchase"] == Decimal("1234.50")


def test_foreign_currency_requires_rate(two_accounts):
    product = make_product(two_accounts[0])
    for rate in ["", "0"]:
        form = cost_form(product, currency="USD", fx_rate_to_sar=rate)
        assert not form.is_valid()
        assert "fx_rate_to_sar" in form.errors
    form = cost_form(product, currency="USD", fx_rate_to_sar="3.75")
    assert form.is_valid(), form.errors
    assert form.cleaned_data["fx_rate_to_sar"] == Decimal("3.75")


def test_duplicate_channel_listing_rejected(seller):
    client, account, _ = seller
    product = make_product(account)
    make_listing(product, "amazon_sa")
    response = client.post(reverse("listing_create", args=[product.pk]), listing_data())
    assert response.status_code == 200  # form shown again with the error
    assert "This product is already listed on that channel." in response.content.decode()
    assert Listing.objects.for_account(account).count() == 1


def test_cost_history_kept(seller):
    client, account, _ = seller
    product = make_product(account)
    old = make_cost(product, purchase="30", effective_from=date(2026, 1, 1))
    client.post(reverse("cost_create", args=[product.pk]),
                cost_data(purchase="35", effective_from="2026-02-01"))
    assert product.current_cost.purchase == Decimal("35.00")
    assert ProductCost.objects.for_account(account).filter(pk=old.pk).exists()
    assert product.costs.count() == 2


# --- MoneyField -------------------------------------------------------------------------


def test_money_field_rejects_text_with_friendly_error():
    field = MoneyField(max_digits=12, decimal_places=2)
    with pytest.raises(ValidationError) as excinfo:
        field.clean("abc")
    assert "Enter an amount like 99.50" in str(excinfo.value)


def test_money_field_rejects_negative_and_too_many_decimals():
    field = MoneyField(max_digits=12, decimal_places=2)
    for bad in ["-4", "1.234"]:
        with pytest.raises(ValidationError):
            field.clean(bad)


def test_money_field_accepts_arabic_decimal_separator():
    field = MoneyField(max_digits=12, decimal_places=2)
    assert field.clean("٩٩٫٥٠") == Decimal("99.50")


# --- Product form -----------------------------------------------------------------------


def test_product_needs_a_name(two_accounts):
    form = ProductForm(data={"sku": "X"}, account=two_accounts[0])
    assert not form.is_valid()
    assert "Enter an English or an Arabic name." in form.errors["name_ar"]


def test_product_sku_unique_per_account(two_accounts):
    account_a, account_b = two_accounts
    make_product(account_a, sku="DUP")
    form = ProductForm(data={"name_en": "Second", "sku": "DUP"}, account=account_a)
    assert not form.is_valid()
    assert "You already have a product with this SKU." in form.errors["sku"]
    # Another seller may use the same SKU.
    other = ProductForm(data={"name_en": "Theirs", "sku": "DUP"}, account=account_b)
    assert other.is_valid(), other.errors


def test_product_edit_keeps_its_own_sku(two_accounts):
    product = make_product(two_accounts[0], sku="SAME")
    form = ProductForm(data={"name_en": "Renamed", "sku": "SAME"}, instance=product,
                       account=two_accounts[0])
    assert form.is_valid(), form.errors


def test_post_cannot_choose_the_account(seller):
    client, account, other = seller
    client.post(reverse("product_create"), {"name_en": "Mine", "sku": "MINE-1",
                                            "account": other.pk})
    assert Product.objects.for_account(account).get().name_en == "Mine"
    assert Product.objects.for_account(other).count() == 0


def test_product_create_with_errors_shows_form(seller):
    client, account, _ = seller
    response = client.post(reverse("product_create"), {"sku": "NO-NAME"})
    assert response.status_code == 200
    html = response.content.decode()
    assert "Enter an English or an Arabic name." in html
    assert 'aria-invalid="true"' in html
    assert Product.objects.for_account(account).count() == 0


def test_product_edit(seller):
    client, account, _ = seller
    product = make_product(account, name_en="Old")
    response = client.post(reverse("product_edit", args=[product.pk]),
                           {"name_en": "New", "sku": product.sku})
    assert response.status_code == 302
    product.refresh_from_db()
    assert product.name_en == "New"


def test_product_delete_confirms_on_get_and_deletes_on_post(seller):
    client, account, _ = seller
    product = make_product(account)
    make_cost(product, purchase="5")
    make_listing(product)
    url = reverse("product_delete", args=[product.pk])
    response = client.get(url)
    assert response.status_code == 200
    assert "Delete" in response.content.decode()
    assert Product.objects.for_account(account).count() == 1  # GET never deletes
    response = client.post(url)
    assert response.status_code == 302
    assert response.url == reverse("product_list")
    assert Product.objects.for_account(account).count() == 0
    assert Listing.objects.for_account(account).count() == 0


# --- Product list -----------------------------------------------------------------------


def test_list_only_shows_own_products(seller):
    client, account, other = seller
    make_product(account, sku="MINE-1", name_en="My kettle")
    make_product(other, sku="THEIRS-1", name_en="Their toaster")
    html = client.get(reverse("product_list")).content.decode()
    assert "My kettle" in html
    assert "Their toaster" not in html
    assert "THEIRS-1" not in html


def test_list_empty_state_has_cta(seller):
    client, _, _ = seller
    html = client.get(reverse("product_list")).content.decode()
    assert "No products yet" in html
    assert reverse("product_create") in html


def test_list_shows_landed_cost_and_channel_count(seller):
    client, account, _ = seller
    product = make_product(account, name_en="Mug")
    make_cost(product, purchase="10", inbound="2.50", currency="USD",
              fx_rate_to_sar=Decimal("3.75"))
    make_listing(product, "amazon_sa")
    make_listing(product, "noon")
    response = client.get(reverse("product_list"))
    row = response.context["products"][0]
    assert row.landed_cost_sar == Decimal("46.88")  # (10 + 2.50) x 3.75 = 46.875
    assert row.channel_count == 2
    assert "46.88" in response.content.decode()


def test_list_ignores_future_costs_for_current_cost(seller):
    client, account, _ = seller
    product = make_product(account)
    today = timezone.localdate()
    make_cost(product, purchase="10", effective_from=today)
    make_cost(product, purchase="99", effective_from=today + timedelta(days=30))
    row = client.get(reverse("product_list")).context["products"][0]
    assert row.landed_cost_sar == Decimal("10.00")


def test_list_paginates_by_25(seller):
    client, account, _ = seller
    for i in range(30):
        make_product(account, sku=f"P-{i}", name_en=f"Product {i}")
    first = client.get(reverse("product_list"))
    assert len(first.context["products"]) == 25
    second = client.get(reverse("product_list") + "?page=2")
    assert len(second.context["products"]) == 5


# --- Costs ------------------------------------------------------------------------------


def test_sar_cost_forces_rate_one(two_accounts):
    form = cost_form(make_product(two_accounts[0]), currency="SAR", fx_rate_to_sar="3.75")
    assert form.is_valid(), form.errors
    assert form.save().fx_rate_to_sar == Decimal("1")


def test_blank_cost_components_save_as_zero(two_accounts):
    form = cost_form(make_product(two_accounts[0]))
    assert form.is_valid(), form.errors
    cost = form.save()
    assert cost.inbound_shipping == Decimal("0")
    assert cost.other == Decimal("0")


def test_purchase_price_is_required(two_accounts):
    form = cost_form(make_product(two_accounts[0]), purchase="")
    assert "purchase" in form.errors


def test_detail_shows_sar_landed_cost(seller):
    client, account, _ = seller
    product = make_product(account)
    make_cost(product, purchase="20", currency="USD", fx_rate_to_sar=Decimal("3.75"))
    response = client.get(reverse("product_detail", args=[product.pk]))
    assert response.context["landed_cost_sar"] == Decimal("75.00")
    assert "75.00" in response.content.decode()


def test_htmx_cost_create_returns_costs_section(seller):
    client, account, _ = seller
    product = make_product(account)
    response = client.post(reverse("cost_create", args=[product.pk]), cost_data(), **HX)
    assert response.status_code == 200
    assert response["HX-Retarget"] == "#costs-section"
    assert response["HX-Reswap"] == "outerHTML"
    html = response.content.decode()
    assert 'id="costs-section"' in html
    assert "<html" not in html  # a partial, not the whole page
    assert 'hx-swap-oob' in html  # the success message updates the messages area
    assert product.costs.count() == 1


def test_htmx_cost_errors_rerender_form_in_place(seller):
    client, account, _ = seller
    product = make_product(account)
    response = client.post(reverse("cost_create", args=[product.pk]),
                           cost_data(purchase="abc"), **HX)
    assert response.status_code == 200
    assert "HX-Retarget" not in response
    html = response.content.decode()
    assert "Enter an amount like 99.50" in html
    assert 'id="cost-form"' in html
    assert "<html" not in html
    assert product.costs.count() == 0


def test_cost_get_without_htmx_renders_full_page(seller):
    client, account, _ = seller
    product = make_product(account)
    response = client.get(reverse("cost_create", args=[product.pk]))
    assert response.status_code == 200
    html = response.content.decode()
    assert "<html" in html
    assert 'name="purchase"' in html


# --- Listings ---------------------------------------------------------------------------


def test_listing_form_excludes_channels_already_used(two_accounts):
    product = make_product(two_accounts[0])
    make_listing(product, "amazon_sa")
    form = ListingForm(account=product.account, product=product)
    codes = {c.code for c in form.fields["channel"].queryset}
    assert "amazon_sa" not in codes
    assert "noon" in codes


def test_listing_edit_form_keeps_its_own_channel(two_accounts):
    product = make_product(two_accounts[0])
    listing = make_listing(product, "amazon_sa")
    form = ListingForm(account=product.account, product=product, instance=listing)
    assert "amazon_sa" in {c.code for c in form.fields["channel"].queryset}


def test_listing_category_must_belong_to_channel(two_accounts):
    make_schedule("noon", category_code="apparel_footwear")
    make_schedule("amazon_sa", category_code="apparel")
    product = make_product(two_accounts[0])

    def build(**data):
        instance = Listing(account=product.account, product=product)
        return ListingForm(data=listing_data(**data), instance=instance,
                           account=product.account, product=product)

    assert build(category_code="apparel").is_valid()
    form = build(category_code="apparel_footwear")
    assert not form.is_valid()
    assert "category_code" in form.errors


def test_listing_fulfilment_method_must_match_channel(two_accounts):
    product = make_product(two_accounts[0])
    instance = Listing(account=product.account, product=product)
    form = ListingForm(data=listing_data(fulfilment_method="fbn"), instance=instance,
                       account=product.account, product=product)
    assert not form.is_valid()
    assert "fulfilment_method" in form.errors


def test_htmx_listing_create_returns_listings_section(seller):
    client, account, _ = seller
    product = make_product(account)
    response = client.post(reverse("listing_create", args=[product.pk]),
                           listing_data("noon"), **HX)
    assert response.status_code == 200
    assert response["HX-Retarget"] == "#listings-section"
    html = response.content.decode()
    assert 'id="listings-section"' in html
    assert "Noon" in html
    assert Listing.objects.for_account(account).count() == 1


def test_htmx_listing_errors_rerender_form(seller):
    client, account, _ = seller
    product = make_product(account)
    response = client.post(reverse("listing_create", args=[product.pk]),
                           listing_data(price="lots"), **HX)
    assert response.status_code == 200
    assert "HX-Retarget" not in response
    assert "Enter an amount like 99.50" in response.content.decode()


def test_listing_edit_full_page_and_htmx(seller):
    client, account, _ = seller
    product = make_product(account)
    listing = make_listing(product, "amazon_sa", price="99")
    url = reverse("listing_edit", args=[listing.pk])

    full = client.get(url).content.decode()
    assert "<html" in full
    partial = client.get(url, **HX).content.decode()
    assert "<html" not in partial
    assert f'id="listing-{listing.pk}"' in partial

    response = client.post(url, listing_data(price="120"))
    assert response.status_code == 302
    listing.refresh_from_db()
    assert listing.price == Decimal("120.00")

    response = client.post(url, listing_data(price="130"), **HX)
    assert response["HX-Retarget"] == "#listings-section"
    listing.refresh_from_db()
    assert listing.price == Decimal("130.00")


def test_listing_delete_confirms_then_deletes(seller):
    client, account, _ = seller
    product = make_product(account)
    listing = make_listing(product)
    url = reverse("listing_delete", args=[listing.pk])
    assert client.get(url).status_code == 200
    assert Listing.objects.for_account(account).count() == 1
    response = client.post(url)
    assert response.status_code == 302
    assert response.url == reverse("product_detail", args=[product.pk])
    assert Listing.objects.for_account(account).count() == 0


def test_htmx_listing_delete_returns_section(seller):
    client, account, _ = seller
    product = make_product(account)
    listing = make_listing(product)
    response = client.post(reverse("listing_delete", args=[listing.pk]), **HX)
    assert response.status_code == 200
    assert response["HX-Retarget"] == "#listings-section"
    assert Listing.objects.for_account(account).count() == 0


def test_detail_page_has_inline_htmx_forms(seller):
    client, account, _ = seller
    product = make_product(account)
    html = client.get(reverse("product_detail", args=[product.pk])).content.decode()
    assert f'hx-post="{reverse("cost_create", args=[product.pk])}"' in html
    assert f'hx-post="{reverse("listing_create", args=[product.pk])}"' in html
    # Without JS the same forms post normally.
    assert f'action="{reverse("cost_create", args=[product.pk])}"' in html


@pytest.mark.parametrize("lang", ["en", "ar"])
def test_detail_renders_full_product_in_both_languages(seller, lang):
    """Smoke test of every panel: foreign-currency cost with history, two listings."""
    client, account, _ = seller
    product = make_product(account, name_en="Mug", name_ar="كوب", weight_g=350,
                           longest_cm=Decimal("12.5"))
    make_cost(product, purchase="8", currency="USD", fx_rate_to_sar=Decimal("3.75"),
              effective_from=date(2026, 1, 1))
    make_cost(product, purchase="9", effective_from=timezone.localdate() + timedelta(days=9))
    make_listing(product, "amazon_sa", price="115")
    make_listing(product, "noon", price="109", own_shipping=Decimal("12"),
                 fulfilment_fee_override=Decimal("7"))
    url = f"/{lang}" + reverse("product_detail", args=[product.pk])[3:]
    response = client.get(url)
    assert response.status_code == 200
    html = response.content.decode()
    assert "30.00" in html  # 8 USD x 3.75
    assert "3.75" in html and "3.750000" not in html
    assert "12.5" in html
    assert html.count('class="card" aria-labelledby="listing-') == 2
    if lang == "ar":
        assert "كوب" in html and "نون" in html  # Arabic product and channel names


def test_listing_choices_ignore_other_accounts_listings(two_accounts):
    """Another seller's listings never affect which channels this product may use."""
    account_a, account_b = two_accounts
    mine = make_product(account_a, sku="SAME-SKU")
    theirs = make_product(account_b, sku="SAME-SKU")
    make_listing(theirs, "noon")
    form = ListingForm(account=account_a, product=mine)
    assert "noon" in {c.code for c in form.fields["channel"].queryset}


# --- Fix round 1 ------------------------------------------------------------------------


@pytest.mark.parametrize(("vat_registered", "landed"), [(True, "100.00"), (False, "115.00")])
def test_landed_cost_follows_engine_vat_rule(seller, vat_registered, landed):
    """A VAT-inclusive 115.00 cost: a registered seller reclaims the 15.00 VAT."""
    client, account, _ = seller
    account.vat_registered = vat_registered
    account.save()
    product = make_product(account)
    make_cost(product, purchase="115", vat_inclusive=True)

    row = client.get(reverse("product_list")).context["products"][0]
    assert row.landed_cost_sar == Decimal(landed)

    response = client.get(reverse("product_detail", args=[product.pk]))
    assert response.context["landed_cost_sar"] == Decimal(landed)
    html = response.content.decode()
    if vat_registered:
        assert "Paid incl. VAT:" in html and "115.00" in html
    else:
        assert "Paid incl. VAT:" not in html


def test_landed_cost_matches_the_engine_breakdown(two_accounts):
    from catalog.services import landed_cost_sar, listing_breakdown

    account = two_accounts[0]
    account.vat_registered = True
    account.save()
    make_schedule()
    product = make_product(account)
    cost = make_cost(product, purchase="9.99", inbound="1.01", currency="USD",
                     fx_rate_to_sar=Decimal("3.7512"), vat_inclusive=True)
    result = listing_breakdown(make_listing(product), on=date(2026, 6, 1))
    assert landed_cost_sar(cost, True) == result.landed_cost


def test_foreign_cost_line_is_marked_approximate(seller):
    client, account, _ = seller
    product = make_product(account)
    make_cost(product, purchase="5.20", inbound="0.80", currency="USD",
              fx_rate_to_sar=Decimal("3.75"))
    html = client.get(reverse("product_detail", args=[product.pk])).content.decode()
    assert "&asymp;" in html or "≈" in html


def _bypass_sku_check(monkeypatch):
    """Simulate a double-submit: both requests pass the form's SKU check."""
    monkeypatch.setattr(ProductForm, "clean_sku", lambda form: form.cleaned_data["sku"])


def test_double_submit_product_shows_form_error_not_500(seller, monkeypatch):
    client, account, _ = seller
    make_product(account, sku="RACE")
    _bypass_sku_check(monkeypatch)
    response = client.post(reverse("product_create"), {"name_en": "Second", "sku": "RACE"})
    assert response.status_code == 200
    assert "You already have a product with this SKU." in response.content.decode()
    assert Product.objects.for_account(account).count() == 1


def test_double_submit_product_edit_shows_form_error(seller, monkeypatch):
    client, account, _ = seller
    make_product(account, sku="TAKEN")
    product = make_product(account, sku="MINE")
    _bypass_sku_check(monkeypatch)
    response = client.post(reverse("product_edit", args=[product.pk]),
                           {"name_en": "Mine", "sku": "TAKEN"})
    assert response.status_code == 200
    assert "You already have a product with this SKU." in response.content.decode()
    product.refresh_from_db()
    assert product.sku == "MINE"


def _bypass_channel_exclusion(monkeypatch):
    """Simulate a double-submit: the form still offers the channel that is now taken."""
    from catalog.models import Channel

    original_init = ListingForm.__init__

    def init(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        self.fields["channel"].queryset = Channel.objects.all()

    monkeypatch.setattr(ListingForm, "__init__", init)


@pytest.mark.parametrize("headers", [{}, HX], ids=["plain", "htmx"])
def test_double_submit_listing_shows_form_error_not_500(seller, monkeypatch, headers):
    client, account, _ = seller
    product = make_product(account)
    make_listing(product, "amazon_sa")
    _bypass_channel_exclusion(monkeypatch)
    response = client.post(reverse("listing_create", args=[product.pk]), listing_data(),
                           **headers)
    assert response.status_code == 200
    assert "HX-Retarget" not in response
    assert "This product is already listed on that channel." in response.content.decode()
    assert Listing.objects.for_account(account).count() == 1


def test_double_submit_listing_edit_shows_form_error(seller, monkeypatch):
    client, account, _ = seller
    product = make_product(account)
    make_listing(product, "amazon_sa")
    noon = make_listing(product, "noon")
    _bypass_channel_exclusion(monkeypatch)
    response = client.post(reverse("listing_edit", args=[noon.pk]), listing_data("amazon_sa"))
    assert response.status_code == 200
    assert "This product is already listed on that channel." in response.content.decode()
    noon.refresh_from_db()
    assert noon.channel.code == "noon"


def test_sar_cost_ignores_a_bad_rate(two_accounts):
    form = cost_form(make_product(two_accounts[0]), currency="SAR", fx_rate_to_sar="abc")
    assert form.is_valid(), form.errors
    assert form.save().fx_rate_to_sar == Decimal("1")


def test_category_names_follow_the_page_language(seller):
    from django.utils import translation

    client, account, _ = seller
    make_schedule("amazon_sa", category_code="toys",
                  category_name_en="Toys and games", category_name_ar="ألعاب")
    with translation.override("ar"):
        choices = ProductForm(account=account).fields["category_code"].choices
    labels = [label for _group, options in choices[1:] for _code, label in options]
    assert "ألعاب" in labels

    product = make_product(account, category_code="toys")
    make_listing(product, "amazon_sa", category_code="toys")
    # Explicit prefixes: translation.override() above changes what reverse() returns.
    path = f"/products/{product.pk}/"
    en = client.get("/en" + path).content.decode()
    assert "Toys and games" in en
    ar = client.get("/ar" + path).content.decode()
    assert "ألعاب" in ar


def test_back_link_uses_direction_aware_icon(seller):
    client, account, _ = seller
    product = make_product(account)
    html = client.get(reverse("product_detail", args=[product.pk])).content.decode()
    assert 'class="back-link"' in html
    assert "icon-directional" in html
    assert "&larr;" not in html and "←" not in html


# --- Edit and delete a saved cost (Plan 2, Task 3) ---------------------------------------


def test_cost_edit_updates_profit(seller):
    client, account, _ = seller
    make_schedule(referral_pct=Decimal("0.10"))
    product = make_product(account)
    cost = make_cost(product, purchase="40")
    listing = make_listing(product, price="100")
    url = reverse("cost_edit", args=[cost.pk])
    profit_before = listing_breakdown(listing, on=timezone.localdate()).profit

    # GET: the full page without HTMX, only the form partial with it.
    assert "<html" in client.get(url).content.decode()
    partial = client.get(url, **HX).content.decode()
    assert "<html" not in partial
    assert 'value="40.00"' in partial

    # Plain POST: saved, then redirected back to the product page.
    response = client.post(url, cost_data(purchase="60"))
    assert response.status_code == 302
    assert response.url == reverse("product_detail", args=[product.pk])
    cost.refresh_from_db()
    assert cost.purchase == Decimal("60.00")
    assert ProductCost.objects.for_account(account).count() == 1  # edited, not added

    # HTMX POST: the costs section comes back, and the profit card uses the new cost.
    response = client.post(url, cost_data(purchase="50"), **HX)
    assert response["HX-Retarget"] == "#costs-section"
    assert 'id="costs-section"' in response.content.decode()
    # The profit engine now uses the edited cost: 10 SAR more cost, 10 SAR less profit.
    profit_after = listing_breakdown(listing, on=timezone.localdate()).profit
    assert profit_after == profit_before - Decimal("10")

    # A validation error returns the form again (200) and saves nothing.
    response = client.post(url, cost_data(purchase="abc"), **HX)
    assert response.status_code == 200
    assert "Enter an amount like 99.50" in response.content.decode()
    cost.refresh_from_db()
    assert cost.purchase == Decimal("50.00")


def test_cost_delete_falls_back_to_previous_cost(seller):
    client, account, _ = seller
    product = make_product(account)
    make_cost(product, purchase="30", effective_from=date(2026, 1, 1))
    newer = make_cost(product, purchase="35", effective_from=date(2026, 2, 1))
    assert product.current_cost.purchase == Decimal("35.00")
    url = reverse("cost_delete", args=[newer.pk])

    assert client.get(url).status_code == 200  # confirmation page, nothing deleted yet
    assert product.costs.count() == 2

    response = client.post(url, **HX)
    assert response.status_code == 200
    assert response["HX-Retarget"] == "#costs-section"
    assert product.costs.count() == 1
    fresh = Product.objects.for_account(account).get(pk=product.pk)
    assert fresh.current_cost.purchase == Decimal("30.00")


def test_cost_delete_without_htmx_redirects(seller):
    client, account, _ = seller
    product = make_product(account)
    cost = make_cost(product, purchase="30")
    response = client.post(reverse("cost_delete", args=[cost.pk]))
    assert response.status_code == 302
    assert response.url == reverse("product_detail", args=[product.pk])
    assert not ProductCost.objects.for_account(account).exists()


def test_cost_edit_other_account_404(seller):
    client, _account, other = seller
    cost = make_cost(make_product(other), purchase="30")
    assert client.get(reverse("cost_edit", args=[cost.pk])).status_code == 404
    assert client.post(reverse("cost_edit", args=[cost.pk]), cost_data()).status_code == 404
    assert client.post(reverse("cost_delete", args=[cost.pk])).status_code == 404
    cost.refresh_from_db()
    assert cost.purchase == Decimal("30.00")  # untouched


def test_cost_delete_requires_post(seller):
    """A GET only shows the confirmation page; it never deletes."""
    client, account, _ = seller
    cost = make_cost(make_product(account), purchase="30")
    response = client.get(reverse("cost_delete", args=[cost.pk]))
    assert response.status_code == 200
    assert ProductCost.objects.for_account(account).count() == 1


def test_cost_history_has_edit_and_delete_actions(seller):
    client, account, _ = seller
    product = make_product(account)
    cost = make_cost(product, purchase="30")
    html = client.get(reverse("product_detail", args=[product.pk])).content.decode()
    assert reverse("cost_edit", args=[cost.pk]) in html
    assert reverse("cost_delete", args=[cost.pk]) in html
