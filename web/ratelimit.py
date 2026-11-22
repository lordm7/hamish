"""Helpers for django-ratelimit (the public calculator's rate limit)."""


def client_ip(request):
    """The visitor's IP address, for rate limiting.

    On the host the app sits behind a proxy, so REMOTE_ADDR is the proxy's address and
    every visitor would share one limit. The proxy appends the address it saw to the END
    of X-Forwarded-For; anything before that was sent by the visitor and can be forged,
    so we take only the last entry. Without the header (local development, tests) the
    connection's own address is used.
    """
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if forwarded:
        return forwarded.split(",")[-1].strip()
    return request.META["REMOTE_ADDR"]
