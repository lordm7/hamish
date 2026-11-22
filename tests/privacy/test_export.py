"""Data export: a ZIP with every account-owned model, own account only, no secrets."""

import io
import json
import zipfile

import pytest
from django.urls import reverse

from privacy.services import export_account, owned_models
from tests.privacy.helpers import REFRESH, TOKEN, fill_account

pytestmark = pytest.mark.django_db


def open_zip(data):
    return zipfile.ZipFile(io.BytesIO(data))


def test_export_contains_every_account_owned_model(two_accounts):
    account, _other = two_accounts
    fill_account(account)
    archive = open_zip(export_account(account))
    names = set(archive.namelist())
    assert {"account.json", "README.txt"} <= names
    models = owned_models()
    assert len(models) >= 7  # catalog + integrations models
    for model in models:
        rows = json.loads(archive.read(f"{model._meta.label_lower}.json"))
        assert len(rows) == model.objects.for_account(account).count()
    # Rows really are in there (not just empty files).
    assert len(json.loads(archive.read("catalog.product.json"))) == 1


def test_export_excludes_tokens_and_password(two_accounts):
    account, _other = two_accounts
    fill_account(account)
    user = account.memberships.get().user
    archive = open_zip(export_account(account))
    everything = "".join(archive.read(name).decode() for name in archive.namelist())
    assert TOKEN not in everything and REFRESH not in everything
    assert "access_token" not in everything and "refresh_token" not in everything
    assert user.password not in everything
    assert user.email in archive.read("account.json").decode()


def test_export_only_own_account(two_accounts):
    account_a, account_b = two_accounts
    fill_account(account_a, merchant_id="a", sku="A-ONLY")
    fill_account(account_b, merchant_id="b", sku="B-ONLY")
    archive = open_zip(export_account(account_a))
    everything = "".join(archive.read(name).decode() for name in archive.namelist())
    assert "A-ONLY" in everything
    assert "B-ONLY" not in everything and "b@example.com" not in everything


def test_export_download_is_a_zip_post(client, two_accounts):
    account, _other = two_accounts
    client.force_login(account.memberships.get().user)
    assert client.get(reverse("data_export")).status_code == 200
    response = client.post(reverse("data_export"))
    assert response["Content-Type"] == "application/zip"
    assert response["Content-Disposition"].startswith('attachment; filename="hamish-export-')
    assert response["Content-Disposition"].endswith('.zip"')
