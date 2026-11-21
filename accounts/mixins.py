"""Helpers that views use to stay inside the current seller's Account."""

from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404
from django.shortcuts import get_object_or_404

from .models import Membership


class AccountRequiredMixin(LoginRequiredMixin):
    """Anonymous users go to the login page; logged-in users without an Account get 404."""

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and getattr(request, "account", None) is None:
            raise Http404("No seller account for this user.")
        return super().dispatch(request, *args, **kwargs)


def get_owned_or_404(model, account, **lookup):
    """Fetch one AccountOwned object that belongs to `account`, else 404.

    Another seller's object gives the same 404 as a missing one, so a user cannot even
    learn that the id exists.
    """
    return get_object_or_404(model.objects.for_account(account), **lookup)


OWNER_ROLE = "owner"


def is_account_owner(user, account):
    """True when `user` is an owner of `account` (Membership.role == "owner").

    Every membership is an owner today (one user per account), but settings that change
    the numbers for the whole account check this, so adding staff members later cannot
    quietly give them that power.
    """
    if not user.is_authenticated or account is None:
        return False
    return Membership.objects.filter(user=user, account=account, role=OWNER_ROLE).exists()
