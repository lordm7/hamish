"""Shared pytest fixtures."""

import pytest
from django.conf import settings
from django.core.cache import cache
from django.utils import translation

from tests.factories import make_account, make_user


@pytest.fixture(autouse=True)
def default_language():
    """Every test starts in the default language (English).

    LocaleMiddleware activates the language of each request (e.g. Arabic for /ar/) and
    never switches it back, so without this a test would inherit the last language an
    earlier test used: reverse() would build /ar/ URLs and messages would be Arabic.
    """
    with translation.override(settings.LANGUAGE_CODE):
        yield


@pytest.fixture(autouse=True)
def clear_cache():
    """The rate limiter counts requests in the cache; start every test with a clean one,
    so one test's calculator posts never count against another's."""
    cache.clear()


@pytest.fixture
def two_accounts(db):
    """Two sellers, each with a user and an Account: the basic isolation setup."""
    user_a = make_user("a@example.com")
    user_b = make_user("b@example.com")
    return make_account("Shop A", user=user_a), make_account("Shop B", user=user_b)
