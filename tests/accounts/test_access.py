"""request.account middleware, AccountRequiredMixin and the placeholder dashboard."""

import pytest
from django.contrib.auth.models import AnonymousUser
from django.http import HttpResponse
from django.test import RequestFactory
from django.urls import reverse

from accounts.middleware import CurrentAccountMiddleware
from tests.factories import make_account, make_user

pytestmark = pytest.mark.django_db


def run_middleware(user):
    request = RequestFactory().get("/")
    request.user = user
    CurrentAccountMiddleware(lambda req: HttpResponse("ok"))(request)
    return request


def test_middleware_sets_request_account():
    user = make_user("owner@example.com")
    account = make_account("Owner Shop", user=user)
    assert run_middleware(user).account == account


def test_middleware_sets_none_for_anonymous():
    assert run_middleware(AnonymousUser()).account is None


def test_middleware_sets_none_without_membership():
    assert run_middleware(make_user("lonely@example.com")).account is None


def test_middleware_is_installed_after_authentication(client):
    user = make_user("wired@example.com")
    account = make_account("Wired Shop", user=user)
    client.force_login(user)
    response = client.get(reverse("dashboard"))
    assert response.wsgi_request.account == account


def test_anonymous_redirected_to_login(client):
    response = client.get(reverse("dashboard"))
    assert response.status_code == 302
    assert response.url.startswith(reverse("account_login"))


def test_user_without_account_gets_404(client):
    client.force_login(make_user("noaccount@example.com"))
    assert client.get(reverse("dashboard")).status_code == 404


def test_user_with_account_sees_dashboard(client):
    user = make_user("seller@example.com")
    make_account("Seller Shop", user=user)
    client.force_login(user)
    response = client.get(reverse("dashboard"))
    assert response.status_code == 200
    assert b"Seller Shop" in response.content
