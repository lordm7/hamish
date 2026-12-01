"""The public privacy page, and the links that lead to it."""

import pytest
from django.urls import reverse

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("language", ["en", "ar"])
def test_privacy_page_public_both_languages(client, language):
    response = client.get(f"/{language}/privacy/")
    assert response.status_code == 200
    html = response.content.decode()
    if language == "en":
        assert "pending legal review" in html
        assert "Never stored" in html
    else:
        assert 'dir="rtl"' in html
        assert "pending legal review" not in html  # translated


def test_signup_links_privacy(client):
    html = client.get(reverse("account_signup")).content.decode()
    assert reverse("privacy") in html


def test_footer_links_privacy(client):
    assert reverse("privacy") in client.get(reverse("landing")).content.decode()


def test_settings_has_your_data_card(client, two_accounts):
    account, _other = two_accounts
    client.force_login(account.memberships.get().user)
    html = client.get(reverse("settings")).content.decode()
    assert reverse("data_export") in html and reverse("data_delete") in html


@pytest.mark.parametrize("language", ["en", "ar"])
def test_privacy_page_names_the_providers(client, language):
    """PDPL: the page says where data is processed (outside KSA) and by whom."""
    html = client.get(f"/{language}/privacy/").content.decode()
    for provider in ("<bdi>Render</bdi>", "<bdi>Neon</bdi>", "<bdi>Google</bdi>"):
        assert provider in html
    if language == "en":
        assert "Frankfurt, Germany" in html
        assert "we will list the providers here" not in html  # the old placeholder is gone
    else:
        assert "فرانكفورت" in html
