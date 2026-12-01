"""Shared pytest fixtures."""

import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.utils import translation

from tests.factories import make_account, make_user


@pytest.fixture(scope="session")
def django_db_setup(django_db_setup, django_db_blocker):
    """Load the real fee tables ONCE per test session, right after the test database is
    built (it is then committed, so it is not rolled back between tests).

    Overriding django_db_setup and requesting the original first is the pytest-django way
    to add one-off setup. Before this, a few tests each ran `load_fees` themselves.
    """
    with django_db_blocker.unblock():
        call_command("load_fees", verbosity=0)


@pytest.fixture(autouse=True)
def fee_tables(request):
    """Most tests build their own tiny fee tables with make_schedule(), so they start
    with an EMPTY fee table: the session-loaded real rows are deleted inside the test's
    transaction (rolled back afterwards, so the real rows are back for the next test).
    A test that wants the real researched tables opts in with @pytest.mark.real_fees."""
    uses_db = ("db" in request.fixturenames or "transactional_db" in request.fixturenames
               or request.node.get_closest_marker("django_db"))
    if not uses_db:
        return  # a test that never touches the database
    if request.node.get_closest_marker("real_fees"):
        return
    request.getfixturevalue("db")
    from catalog.models import FeeSchedule

    FeeSchedule.objects.all().delete()  # bands go with their schedule (cascade)


@pytest.fixture(autouse=True)
def default_language():
    """Every test starts in English (the language tests were written for).

    LocaleMiddleware activates the language of each request (e.g. Arabic for /ar/) and
    never switches it back, so without this a test would inherit the last language an
    earlier test used: reverse() would build wrong-prefix URLs.  Hardcoded to "en" because
    most tests use English URLs and check English strings; i18n tests override explicitly.
    """
    with translation.override("en"):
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


@pytest.fixture(autouse=True)
def fresh_category_channels():
    """catalog.services caches which channels name categories. A test's rows are rolled
    back without any signal, so every test starts with an empty cache."""
    import catalog.services

    catalog.services._category_channel_ids = None
    yield
    catalog.services._category_channel_ids = None
