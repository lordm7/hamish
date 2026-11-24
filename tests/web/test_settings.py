"""Task 12: account settings (VAT, margins) and the seller's own fee rates (overrides).

An override is a seller's negotiated rate, e.g. their Salla payment-gateway rate. It turns
"Fees unknown" into a real figure. Percentages are typed as percents (2.5) and stored as
fractions (0.025).
"""

from decimal import Decimal

import pytest
from django.urls import reverse

from accounts.models import Account
from catalog.models import AccountFeeOverride
from tests.factories import (
    channel,
    make_account,
    make_cost,
    make_listing,
    make_product,
    make_schedule,
    make_user,
)
from tests.web.test_breakdown_view import card, detail_html, waterfall_rows, worked_example
from web.forms import AccountSettingsForm, FeeOverrideForm

pytestmark = pytest.mark.django_db

HX = {"HTTP_HX_REQUEST": "true"}



@pytest.fixture
def seller(client, two_accounts):
    """A logged-in client for seller A. Returns (client, account A, account B)."""
    account_a, account_b = two_accounts
    client.force_login(account_a.memberships.get().user)
    return client, account_a, account_b


def settings_data(**overrides):
    data = {"name": "Shop A", "vat_registered": "", "target_margin_pct": "20",
            "thin_margin_pct": "10"}
    data.update(overrides)
    return {key: value for key, value in data.items() if value is not None}


def override_data(channel_code="salla", **overrides):
    data = {"channel": str(channel(channel_code).pk), "category_code": "",
            "referral_pct": "", "payment_pct": "", "fixed_fee": ""}
    data.update(overrides)
    return data


def override_form(account, **overrides):
    return FeeOverrideForm(data=override_data(**overrides),
                           instance=AccountFeeOverride(account=account), account=account)


def settings_form(account, **overrides):
    return AccountSettingsForm(data=settings_data(**overrides), instance=account)


def make_override(account, channel_code="salla", category_code="", **fields):
    return AccountFeeOverride.objects.create(
        account=account, channel=channel(channel_code), category_code=category_code, **fields
    )


# --- The brief's tests ------------------------------------------------------------------


def test_toggle_vat_changes_breakdown(seller):
    client, account, _ = seller
    listing = worked_example(account)  # VAT-registered: profit 9.24
    product = listing.product

    response = client.post(reverse("settings"), settings_data(vat_registered=None))
    assert response.status_code == 302
    account.refresh_from_db()
    assert account.vat_registered is False
    assert waterfall_rows(card(detail_html(client, product), listing))["Profit per sale"] \
        == "18.12"

    client.post(reverse("settings"), settings_data(vat_registered="on"))
    account.refresh_from_db()
    assert account.vat_registered is True
    assert waterfall_rows(card(detail_html(client, product), listing))["Profit per sale"] \
        == "9.24"


@pytest.mark.parametrize(("field", "value", "message"), [
    ("target_margin_pct", "100", "Enter a margin from 0 to 99.99"),
    ("target_margin_pct", "-5", "Enter a margin like 20"),
    ("thin_margin_pct", "abc", "Enter a margin like 20"),
    ("target_margin_pct", "", "This field is required."),
])
def test_threshold_validation(two_accounts, field, value, message):
    form = settings_form(two_accounts[0], **{field: value})
    assert not form.is_valid()
    assert message in form.errors[field]


def test_threshold_accepts_arabic_digits_and_edges(two_accounts):
    account = two_accounts[0]
    form = settings_form(account, target_margin_pct="٩٩٫٩٩", thin_margin_pct="٠")
    assert form.is_valid(), form.errors
    form.save()
    account.refresh_from_db()
    assert account.target_margin_pct == Decimal("99.99")
    assert account.thin_margin_pct == Decimal("0")


def test_thin_margin_cannot_exceed_target(two_accounts):
    form = settings_form(two_accounts[0], target_margin_pct="15", thin_margin_pct="20")
    assert not form.is_valid()
    assert form.errors["thin_margin_pct"] == [
        "The thin-margin line cannot be above your target margin."
    ]
    # Equal is allowed: "thin" then simply means "below my target".
    assert settings_form(two_accounts[0], target_margin_pct="15",
                         thin_margin_pct="15").is_valid()


def test_override_changes_breakdown(seller):
    client, account, _ = seller
    listing = worked_example(account)  # amazon_sa table: payment 0
    response = client.post(reverse("override_create"),
                           override_data("amazon_sa", payment_pct="2.5"), **HX)
    assert response.status_code == 200
    override = AccountFeeOverride.objects.for_account(account).get()
    assert override.payment_pct == Decimal("0.0250")  # typed 2.5 %, stored as a fraction

    html = card(detail_html(client, listing.product), listing)
    rows = waterfall_rows(html)
    assert rows["Payment fee"] == "−2.48"  # 2.5 % of 99.00
    assert rows["Profit per sale"] == "6.76"  # 9.24 - 2.48
    payment_row = html.split("Payment fee")[1].split('<div class="waterfall-row')[0]
    assert "entered by seller" in payment_row


def test_override_isolation_404(seller):
    client, account, other = seller
    theirs = make_override(other, payment_pct=Decimal("0.02"))
    url = reverse("override_delete", args=[theirs.pk])
    assert client.get(url).status_code == 404
    assert client.post(url).status_code == 404
    assert client.post(url, **HX).status_code == 404
    assert AccountFeeOverride.objects.for_account(other).count() == 1


# --- Settings page ----------------------------------------------------------------------


def test_settings_page_shows_current_values(seller):
    client, account, _ = seller
    account.target_margin_pct = Decimal("25")
    account.save()
    response = client.get(reverse("settings"))
    assert response.status_code == 200
    html = response.content.decode()
    assert 'value="Shop A"' in html
    assert 'value="25"' in html  # no trailing ".00"
    assert 'id="fee-overrides"' in html


def test_settings_save_shows_message_and_redirects(seller):
    client, account, _ = seller
    response = client.post(reverse("settings"),
                           settings_data(name="Nour Home", target_margin_pct="30"), follow=True)
    assert response.redirect_chain[-1][0] == reverse("settings")
    assert "Settings saved." in response.content.decode()
    account.refresh_from_db()
    assert (account.name, account.target_margin_pct) == ("Nour Home", Decimal("30"))


def test_settings_errors_rerender_page(seller):
    client, account, _ = seller
    response = client.post(reverse("settings"), settings_data(name=""))
    assert response.status_code == 200
    assert "This field is required." in response.content.decode()
    account.refresh_from_db()
    assert account.name == "Shop A"


def test_settings_name_is_limited_to_120(two_accounts):
    form = settings_form(two_accounts[0], name="x" * 121)
    assert not form.is_valid()
    assert "name" in form.errors


def test_vat_help_text_matches_the_calculator(seller):
    # The same explanation as the calculator, folded away under the VAT checkbox.
    explainer = str(AccountSettingsForm.vat_explainer)
    assert "15% of your price goes to ZATCA" in explainer
    assert "the VAT on fees is a cost" in explainer
    client, _account, _other = seller
    html = client.get(reverse("settings")).content.decode()
    assert "Who has to register?" in html
    assert "15% of your price goes to ZATCA" in html


def test_settings_post_cannot_change_another_account(seller):
    client, account, other = seller
    client.post(reverse("settings"), settings_data(name="Hijack", id=str(other.pk),
                                                   account=str(other.pk)))
    other.refresh_from_db()
    account.refresh_from_db()
    assert other.name == "Shop B"
    assert account.name == "Hijack"  # only the seller's own account changed


def test_target_margin_feeds_the_target_calculator(seller):
    client, account, _ = seller
    listing = worked_example(account)
    client.post(reverse("settings"), settings_data(vat_registered="on", target_margin_pct="30"))
    html = card(detail_html(client, listing.product), listing)
    assert 'value="30"' in html  # the card's target form starts at the seller's target


def test_thin_margin_changes_the_badge(seller):
    client, account, _ = seller
    listing = worked_example(account)  # margin 10.73 %
    client.post(reverse("settings"), settings_data(vat_registered="on", thin_margin_pct="12",
                                                   target_margin_pct="20"))
    assert "badge-thin" in card(detail_html(client, listing.product), listing)


@pytest.fixture
def member(client):
    """A logged-in user whose membership is NOT an owner."""
    user = make_user("member@example.com")
    account = make_account("Shared shop", user=user, role="member")
    client.force_login(user)
    return client, account


def test_non_owner_cannot_open_the_delete_page(member):
    client, account = member
    override = make_override(account, payment_pct=Decimal("0.02"))
    assert client.get(reverse("override_delete", args=[override.pk])).status_code == 403
    assert "Delete" not in client.get(reverse("settings")).content.decode().split(
        'id="fee-overrides"')[1]  # no delete buttons for members


def test_only_owners_can_change_settings(member):
    client, account = member
    html = client.get(reverse("settings")).content.decode()
    assert "Only the account owner can change these settings." in html
    assert client.post(reverse("settings"), settings_data(name="Changed")).status_code == 403
    assert client.post(reverse("override_create"),
                       override_data(payment_pct="2")).status_code == 403
    override = make_override(account, payment_pct=Decimal("0.02"))
    assert client.post(reverse("override_delete", args=[override.pk])).status_code == 403
    account.refresh_from_db()
    assert account.name == "Shared shop"
    assert AccountFeeOverride.objects.for_account(account).count() == 1


def test_settings_requires_login(client):
    response = client.get(reverse("settings"))
    assert response.status_code == 302
    assert response.url.startswith(reverse("account_login"))


def test_nav_has_settings_link_for_signed_in_users(seller, client):
    html = client.get(reverse("dashboard")).content.decode()
    assert f'href="{reverse("settings")}"' in html


def test_nav_has_no_settings_link_for_visitors(client):
    assert reverse("settings") not in client.get("/en/").content.decode()


# --- Override form ----------------------------------------------------------------------


def test_override_form_converts_percent_to_fraction(two_accounts):
    form = override_form(two_accounts[0], referral_pct="12.5", payment_pct="٢٫٥",
                         fixed_fee="1")
    assert form.is_valid(), form.errors
    override = form.save()
    assert override.referral_pct == Decimal("0.125")
    assert override.payment_pct == Decimal("0.025")
    assert override.fixed_fee == Decimal("1")
    assert override.account == two_accounts[0]


def test_override_form_shows_fractions_as_percents(two_accounts):
    override = make_override(two_accounts[0], referral_pct=Decimal("0.1250"),
                             payment_pct=Decimal("0.0250"))
    form = FeeOverrideForm(instance=override, account=two_accounts[0])
    assert form["referral_pct"].value() == Decimal("12.5")
    assert form["payment_pct"].value() == Decimal("2.5")
    assert form["fixed_fee"].value() is None


def test_override_needs_at_least_one_fee(two_accounts):
    form = override_form(two_accounts[0])
    assert not form.is_valid()
    assert "Enter at least one fee" in form.non_field_errors()


def test_override_zero_counts_as_a_fee(two_accounts):
    """0 % is a real rate (e.g. a free plan), not "empty"."""
    form = override_form(two_accounts[0], referral_pct="0")
    assert form.is_valid(), form.errors
    assert form.save().referral_pct == Decimal("0")


@pytest.mark.parametrize("value", ["100", "-1", "abc", "2.555"])
def test_override_percent_range(two_accounts, value):
    form = override_form(two_accounts[0], payment_pct=value)
    assert not form.is_valid()
    assert "payment_pct" in form.errors


def test_override_percent_just_below_100_is_allowed(two_accounts):
    assert override_form(two_accounts[0], payment_pct="99.99").is_valid()


def test_override_duplicate_is_a_form_error(two_accounts):
    account = two_accounts[0]
    make_override(account, payment_pct=Decimal("0.02"))
    form = override_form(account, payment_pct="3")
    assert not form.is_valid()
    assert "You already have your own rates for this channel and category." in \
        form.errors["category_code"]


def test_override_duplicate_check_ignores_other_accounts(two_accounts):
    account, other = two_accounts
    make_override(other, payment_pct=Decimal("0.02"))
    assert override_form(account, payment_pct="3").is_valid()


def test_override_category_choices_follow_the_channel(two_accounts):
    make_schedule("amazon_sa", category_code="kitchen", category_name_en="Kitchen")
    make_schedule("noon", category_code="apparel", category_name_en="Apparel")
    account = two_accounts[0]
    form = FeeOverrideForm(data=override_data("amazon_sa"),
                           instance=AccountFeeOverride(account=account), account=account)
    codes = [code for code, _label in form.fields["category_code"].choices]
    assert codes == ["", "kitchen"]
    assert form.fields["category_code"].choices[0][1] == "All categories"
    refused = override_form(account, channel_code="amazon_sa", category_code="apparel",
                            payment_pct="2")
    assert not refused.is_valid()
    assert "category_code" in refused.errors


def test_override_new_get_swaps_the_category_list(seller):
    """The channel select asks for the form again with ?channel=; htmx keeps only the
    category field from the answer (hx-select)."""
    client, _, _ = seller
    make_schedule("amazon_sa", category_code="kitchen", category_name_en="Kitchen")
    make_schedule("noon", category_code="apparel", category_name_en="Apparel")
    response = client.get(reverse("override_create"),
                          {"channel": channel("noon").pk}, **HX)
    assert response.status_code == 200
    html = response.content.decode()
    assert 'id="override-category"' in html
    assert "Apparel" in html
    assert "Kitchen" not in html
    assert "HX-Request" in response["Vary"]


def test_override_new_get_without_htmx_is_a_full_page(seller):
    client, _, _ = seller
    response = client.get(reverse("override_create"))
    assert response.status_code == 200
    assert 'data-layout="hamish-base"' in response.content.decode()


# --- Override views ---------------------------------------------------------------------


def test_htmx_override_create_returns_section(seller):
    client, account, _ = seller
    response = client.post(reverse("override_create"), override_data(payment_pct="2.2"), **HX)
    assert response.status_code == 200
    assert response["HX-Retarget"] == "#fee-overrides"
    assert response["HX-Reswap"] == "outerHTML"
    html = response.content.decode()
    assert 'id="fee-overrides"' in html
    assert "Salla" in html
    assert 'hx-swap-oob="innerHTML"' in html  # the success message
    assert AccountFeeOverride.objects.for_account(account).count() == 1


def test_htmx_override_errors_rerender_form(seller):
    client, _, _ = seller
    response = client.post(reverse("override_create"), override_data(), **HX)
    assert response.status_code == 200
    assert "HX-Retarget" not in response
    html = response.content.decode()
    assert "Enter at least one fee" in html
    assert 'id="override-form"' in html


def test_plain_override_create_redirects_to_settings(seller):
    client, account, _ = seller
    response = client.post(reverse("override_create"), override_data(payment_pct="2"))
    assert response.status_code == 302
    assert response.url == reverse("settings") + "#fee-overrides"


def test_override_create_cannot_choose_the_account(seller):
    client, account, other = seller
    client.post(reverse("override_create"),
                {**override_data(payment_pct="2"), "account": str(other.pk)})
    assert AccountFeeOverride.objects.for_account(account).count() == 1
    assert AccountFeeOverride.objects.for_account(other).count() == 0


def test_double_submit_override_shows_form_error_not_500(seller, monkeypatch):
    client, account, _ = seller
    make_override(account, payment_pct=Decimal("0.02"))
    # Simulate the race: both requests pass the form's duplicate check.
    monkeypatch.setattr(FeeOverrideForm, "is_duplicate", lambda form, cleaned: False)
    response = client.post(reverse("override_create"), override_data(payment_pct="3"), **HX)
    assert response.status_code == 200
    assert "HX-Retarget" not in response
    assert "You already have your own rates for this channel and category." in \
        response.content.decode()
    assert AccountFeeOverride.objects.for_account(account).count() == 1


def test_override_list_shows_only_own_rows(seller):
    client, account, other = seller
    make_schedule("amazon_sa", category_code="kitchen", category_name_en="Kitchen",
                  category_name_ar="مطبخ")
    make_override(account, "amazon_sa", "kitchen", referral_pct=Decimal("0.12"))
    make_override(account, "salla", payment_pct=Decimal("0.0225"))
    make_override(other, "zid", fixed_fee=Decimal("7.77"))
    html = client.get(reverse("settings")).content.decode()
    section = html[html.index('id="fee-overrides"'):]
    assert "Kitchen" in section
    assert "All categories" in section
    assert "12%" in section
    assert "2.25%" in section
    assert "—" in section  # values left to the fee table
    assert "7.77" not in section
    assert "Zid" not in section.split("<form")[0]  # the table, before the add form
    ar = client.get(reverse("settings").replace("/en/", "/ar/", 1)).content.decode()
    assert "مطبخ" in ar
    assert "2.25%" in ar  # Latin digits and ".", never the localized "2,25"


def test_override_list_empty_state(seller):
    client, _, _ = seller
    html = client.get(reverse("settings")).content.decode()
    assert "No fee rates of your own yet" in html


def test_override_delete_confirms_then_deletes(seller):
    client, account, _ = seller
    override = make_override(account, payment_pct=Decimal("0.02"))
    url = reverse("override_delete", args=[override.pk])
    page = client.get(url)
    assert page.status_code == 200
    assert "Delete these rates?" in page.content.decode()
    assert AccountFeeOverride.objects.for_account(account).count() == 1
    response = client.post(url)
    assert response.status_code == 302
    assert AccountFeeOverride.objects.for_account(account).count() == 0


def test_htmx_override_delete_returns_section(seller):
    client, account, _ = seller
    override = make_override(account, payment_pct=Decimal("0.02"))
    response = client.post(reverse("override_delete", args=[override.pk]), **HX)
    assert response.status_code == 200
    assert response["HX-Retarget"] == "#fee-overrides"
    assert "No fee rates of your own yet" in response.content.decode()


# --- The effect on the numbers ----------------------------------------------------------


def salla_listing(account):
    """A Salla listing with the real table shape: referral 0, payment unknown (null)."""
    make_schedule("salla", referral_pct=Decimal("0"), payment_pct=None, complete=False,
                  gaps=["payment"])
    product = make_product(account)
    make_cost(product, purchase="40")
    return make_listing(product, "salla", price="99")


def test_salla_payment_override_makes_fees_complete(seller):
    client, account, _ = seller
    listing = salla_listing(account)
    before = card(detail_html(client, listing.product), listing)
    assert "badge-unknown" in before
    assert "at most" in before
    assert waterfall_rows(before)["Payment fee"] == "not counted"

    client.post(reverse("override_create"), override_data(payment_pct="2.5"))
    after = card(detail_html(client, listing.product), listing)
    assert "badge-unknown" not in after
    assert "at most" not in after
    assert waterfall_rows(after)["Payment fee"] == "−2.48"


def test_no_category_note_on_a_channel_without_categories(seller):
    """Salla has one rate for everything: a product category is not "missing" there."""
    client, account, _ = seller
    make_schedule("salla", referral_pct=Decimal("0"), payment_pct=Decimal("0.02"))
    product = make_product(account, category_code="kitchen")
    make_cost(product, purchase="40")
    listing = make_listing(product, "salla", price="99")
    html = card(detail_html(client, product), listing)
    assert "the channel's default rate is used" not in html


def test_override_help_explains_the_fallback(two_accounts):
    form = FeeOverrideForm(account=two_accounts[0])
    assert "Empty boxes fall back to your “All categories” rates, then to the fee table." \
        == str(form.fields["category_code"].help_text)


def test_category_override_beats_channel_override(seller):
    client, account, _ = seller
    make_schedule("amazon_sa", category_code="kitchen", category_name_en="Kitchen")
    product = make_product(account, category_code="kitchen")
    make_cost(product, purchase="40")
    listing = make_listing(product, "amazon_sa", price="100",
                           fulfilment_fee_override=Decimal("0"))
    make_override(account, "amazon_sa", "", referral_pct=Decimal("0.10"))
    make_override(account, "amazon_sa", "kitchen", referral_pct=Decimal("0.05"))
    rows = waterfall_rows(card(detail_html(client, product), listing))
    assert rows["Referral fee"] == "−5.00"


def test_unknown_fee_hints_link_to_where_they_can_be_entered(seller):
    client, account, _ = seller
    product = make_product(account)
    make_cost(product, purchase="40")
    listing = make_listing(product, channel_code="noon", price="99")  # noon: no schedule
    html = card(detail_html(client, product), listing)
    settings_link = f'href="{reverse("settings")}#fee-overrides"'
    listing_link = f'href="{reverse("listing_edit", args=[listing.pk])}"'
    assert settings_link in html
    assert listing_link in html
    assert "Unknown: add your rate in Settings" in html
    assert "Unknown: enter your fulfilment fee on the listing" in html


def test_dashboard_uses_overrides_too(seller):
    client, account, _ = seller
    salla_listing(account)
    make_override(account, payment_pct=Decimal("0.025"))
    html = client.get(reverse("dashboard")).content.decode()
    assert "badge-unknown" not in html.split("<tbody")[1]


def test_account_defaults_unchanged():
    """The settings form must not change the model defaults the calculator relies on."""
    assert Account._meta.get_field("thin_margin_pct").default == 10


def test_market_email_setting_saves(seller):
    """Owner unticks "Weekly market email": the account stores False."""
    client, account_a, _ = seller
    assert account_a.market_email is True
    # An unchecked checkbox is simply absent from the POST.
    response = client.post(reverse("settings"), {
        "name": "Shop A", "target_margin_pct": "20", "thin_margin_pct": "10",
    })
    assert response.status_code == 302
    account_a.refresh_from_db()
    assert account_a.market_email is False


def test_member_cannot_change_market_email(client, two_accounts):
    """A non-owner member's POST is refused and the setting stays as it was."""
    account_a, _ = two_accounts
    member = make_user("member@example.com")
    from accounts.models import Membership
    Membership.objects.create(user=member, account=account_a, role="member")
    client.force_login(member)
    response = client.post(reverse("settings"), {
        "name": "Shop A", "target_margin_pct": "20", "thin_margin_pct": "10",
    })
    assert response.status_code == 403
    account_a.refresh_from_db()
    assert account_a.market_email is True
