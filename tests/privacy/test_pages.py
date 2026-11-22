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
