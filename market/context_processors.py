"""Template context for the notification bell in the nav."""

from django.utils.functional import SimpleLazyObject

from .services import bell_count


def market_bell(request):
    """`has_market_bell` (is a seller logged in?) and `market_bell_count` (items needing attention).

    Every render_to_string(..., request=request) runs this processor, including the HTMX
    fragments that never show the nav. So the count is lazy (the queries run only when a
    template reads it) and memoised on the request (at most once per request).
    Anonymous visitors (and staff with no account) get has_market_bell=False and no query.
    """
    account = getattr(request, "account", None)
    if account is None:
        return {"has_market_bell": False}

    def count():
        if not hasattr(request, "_market_bell_count"):
            request._market_bell_count = bell_count(account)
        return request._market_bell_count

    return {"has_market_bell": True, "market_bell_count": SimpleLazyObject(count)}
