"""Account deletion: everything of the account goes, nothing else, and only with proof."""

import pytest
from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.urls import reverse

from accounts.models import Account, Membership
from privacy.models import DeletionLog
from privacy.services import delete_account, owned_models
from tests.factories import DEFAULT_PASSWORD
from tests.privacy.helpers import fill_account

pytestmark = pytest.mark.django_db


def test_delete_leaves_no_rows_for_account(two_accounts):
    account_a, account_b = two_accounts
    user_a = account_a.memberships.get().user
    EmailAddress.objects.create(user=user_a, email=user_a.email, primary=True, verified=True)
    fill_account(account_a, merchant_id="a", sku="A")
    fill_account(account_b, merchant_id="b", sku="B")
    before_b = {m: m.objects.for_account(account_b).count() for m in owned_models()}
    account_a_id = account_a.pk
    gone = Account(pk=account_a_id)  # a stand-in for the deleted account

    delete_account(account_a, user_a)

    for model in owned_models():
        assert model.objects.for_account(gone).count() == 0
        assert model.objects.for_account(account_b).count() == before_b[model]
    assert not Account.objects.filter(pk=account_a_id).exists()
    assert not Membership.objects.filter(account_id=account_a_id).exists()
    assert not get_user_model().objects.filter(email="a@example.com").exists()
    assert not EmailAddress.objects.filter(email="a@example.com").exists()
    assert Account.objects.filter(pk=account_b.pk).exists()
    assert get_user_model().objects.filter(email="b@example.com").exists()


def test_delete_requires_email_and_password(client, two_accounts):
    account, _other = two_accounts
    client.force_login(account.memberships.get().user)
    url = reverse("data_delete")
    assert client.get(url).status_code == 200
    bad_attempts = [
        {"email": "a@example.com", "password": "wrong-password"},
        {"email": "someone-else@example.com", "password": DEFAULT_PASSWORD},
        {"email": "a@example.com"},
    ]
    for data in bad_attempts:
        response = client.post(url, data)
        assert response.status_code == 200
        assert Account.objects.filter(pk=account.pk).exists()
    assert not DeletionLog.objects.exists()

    response = client.post(url, {"email": "A@Example.com", "password": DEFAULT_PASSWORD})
    assert response.status_code == 302
    assert response.url == reverse("landing")
    assert not Account.objects.filter(pk=account.pk).exists()
    # Logged out: the settings page now sends us to the login page.
    assert client.get(reverse("settings")).status_code == 302
    assert not Session.objects.exists()


def test_delete_is_owner_only(client, two_accounts):
    account, _other = two_accounts
    member = account.memberships.get()
    member.role = "member"
    member.save()
    client.force_login(member.user)
    response = client.post(reverse("data_delete"),
                           {"email": "a@example.com", "password": DEFAULT_PASSWORD})
    assert response.status_code == 403
    assert Account.objects.filter(pk=account.pk).exists()


def test_deletion_log_has_no_personal_data(two_accounts):
    account, _other = two_accounts
    user = account.memberships.get().user
    fill_account(account, merchant_id="merchant-xyz", sku="SECRET-SKU")
    delete_account(account, user)
    log = DeletionLog.objects.get()
    assert log.reason == "user_request"
    assert log.counts["catalog.product"] == 1 and log.counts["users"] == 1
    text = f"{log.reason}{log.counts}"
    for secret in ("a@example.com", "Shop A", "merchant-xyz", "SECRET-SKU"):
        assert secret not in text
    assert {f.name for f in DeletionLog._meta.get_fields()} == {"id", "deleted_at", "reason",
                                                                  "counts"}
