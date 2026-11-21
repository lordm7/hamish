"""Signup creates the seller's Account and an owner Membership; email-only login works."""

import pytest
from allauth.account.models import EmailAddress
from django.urls import reverse

from accounts.models import Account, Membership
from accounts.signals import create_account_for_new_user
from tests.factories import DEFAULT_PASSWORD, make_account, make_user

pytestmark = pytest.mark.django_db


def test_signup_creates_account_and_membership(client):
    response = client.post(
        reverse("account_signup"),
        {"email": "nora.shop@example.com", "password1": DEFAULT_PASSWORD,
         "password2": DEFAULT_PASSWORD},
    )
    assert response.status_code == 302
    account = Account.objects.get()
    assert account.name == "nora.shop"
    membership = Membership.objects.get()
    assert membership.account == account
    assert membership.role == "owner"
    assert membership.user.email == "nora.shop@example.com"


def test_signup_form_has_no_username_field(client):
    response = client.get(reverse("account_signup"))
    assert response.status_code == 200
    assert 'name="email"' in response.content.decode()
    assert 'name="username"' not in response.content.decode()


def test_signup_handler_is_atomic(monkeypatch):
    """If creating the Membership fails, the Account must not be left behind."""
    user = make_user("half@example.com")

    def boom(*args, **kwargs):
        raise RuntimeError("membership insert failed")

    monkeypatch.setattr(Membership.objects, "create", boom)
    with pytest.raises(RuntimeError):
        create_account_for_new_user(sender=None, request=None, user=user)
    assert Account.objects.count() == 0


def test_login_by_email_redirects_to_dashboard(client):
    user = make_user("login@example.com")
    make_account("Login Shop", user=user)
    EmailAddress.objects.create(user=user, email=user.email, verified=True, primary=True)
    response = client.post(
        reverse("account_login"), {"login": "login@example.com", "password": DEFAULT_PASSWORD}
    )
    assert response.status_code == 302
    assert response.url == reverse("dashboard")
