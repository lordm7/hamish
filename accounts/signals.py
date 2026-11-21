"""When a seller signs up, give them their own Account and make them its owner."""

from allauth.account.signals import user_signed_up
from django.db import transaction
from django.dispatch import receiver

from .models import Account, Membership


@receiver(user_signed_up)
def create_account_for_new_user(sender, request, user, **kwargs):
    """Create the Account (named after the email's local part) and an owner Membership.

    Both rows are created in one transaction: either both exist or neither does, so a
    user can never end up with a half-made account.
    """
    name = user.email.split("@")[0][:120] or "My shop"
    with transaction.atomic():
        account = Account.objects.create(name=name)
        Membership.objects.create(user=user, account=account, role="owner")
