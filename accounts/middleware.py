"""Puts the logged-in seller's Account on every request as `request.account`."""

from .models import Membership


class CurrentAccountMiddleware:
    """Sets `request.account` to the user's Account, or None.

    None means: anonymous visitor, or a logged-in user with no Membership (for example
    a staff user). Must come after AuthenticationMiddleware, which sets `request.user`.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.account = self._account_for(request.user)
        return self.get_response(request)

    @staticmethod
    def _account_for(user):
        if not user.is_authenticated:
            return None
        membership = Membership.objects.select_related("account").filter(user=user).first()
        return membership.account if membership else None
