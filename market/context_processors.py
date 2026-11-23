"""Template context for the notification bell in the nav."""

from .services import bell_count


def market_bell(request):
    """`market_bell_count`: items needing attention, only for a logged-in seller.

    Anonymous visitors (and staff with no account) get nothing, so no query runs for them.
    """
    account = getattr(request, "account", None)
    if account is None:
        return {}
    return {"market_bell_count": bell_count(account)}
