"""The SECRET_KEY guard in config/settings.py (require_secret_key)."""

import pytest
from django.core.exceptions import ImproperlyConfigured

from config.settings import DEV_SECRET_KEY, require_secret_key


def test_debug_allows_the_dev_key():
    assert require_secret_key(True, DEV_SECRET_KEY) == DEV_SECRET_KEY


@pytest.mark.parametrize("key", ["", DEV_SECRET_KEY, "change-me"])
def test_production_refuses_a_missing_or_placeholder_key(key):
    with pytest.raises(ImproperlyConfigured, match="SECRET_KEY"):
        require_secret_key(False, key)


def test_production_accepts_a_real_key():
    key = "a-long-random-production-key-1234567890"
    assert require_secret_key(False, key) == key


def test_testserver_is_not_in_the_default_allowed_hosts():
    """pytest-django adds "testserver" itself; production defaults must not list it."""
    from config import settings

    assert settings.ALLOWED_HOSTS_DEFAULT == ["localhost", "127.0.0.1"]
