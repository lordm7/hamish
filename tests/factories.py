"""Small helper functions that create test data.

Plain functions (no factory_boy dependency): easy to read and enough for now.
"""

from django.contrib.auth import get_user_model

from accounts.models import Account, Membership

DEFAULT_PASSWORD = "a-Strong-pass-123"


def make_user(email="seller@example.com", password=DEFAULT_PASSWORD):
    """Create a user. allauth logs in by email; the username is just filled in."""
    User = get_user_model()
    return User.objects.create_user(username=email, email=email, password=password)


def make_account(name="Shop", user=None, role="owner"):
    """Create an Account, and a Membership for `user` if one is given."""
    account = Account.objects.create(name=name)
    if user is not None:
        Membership.objects.create(user=user, account=account, role=role)
    return account
