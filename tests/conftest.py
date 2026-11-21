"""Shared pytest fixtures."""

import pytest

from tests.factories import make_account, make_user


@pytest.fixture
def two_accounts(db):
    """Two sellers, each with a user and an Account: the basic isolation setup."""
    user_a = make_user("a@example.com")
    user_b = make_user("b@example.com")
    return make_account("Shop A", user=user_a), make_account("Shop B", user=user_b)
