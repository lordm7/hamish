"""Every catalog admin page loads for staff (owned models must not trip the account guard)."""

from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from tests.factories import make_actual, make_cost, make_listing, make_product, make_schedule

MODELS = ["channel", "feeschedule", "accountfeeoverride", "product", "productcost", "listing",
          "actualfeesummary"]


@pytest.mark.django_db
@pytest.mark.parametrize("model", MODELS)
def test_admin_changelist_and_add_load(client, two_accounts, model):
    a, _ = two_accounts
    product = make_product(a)
    make_cost(product, purchase="1")
    make_listing(product)
    make_actual(product, referral_per_unit=D("1"))
    make_schedule(bands=[(500, 30, 8)])
    admin_user = get_user_model().objects.create_superuser("admin", "admin@example.com", "pw")
    client.force_login(admin_user)
    assert client.get(reverse(f"admin:catalog_{model}_changelist")).status_code == 200
    assert client.get(reverse(f"admin:catalog_{model}_add")).status_code == 200
