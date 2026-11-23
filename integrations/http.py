"""The ONLY place that talks to the internet (architecture rule, enforced by a test).

Every outgoing request goes through `client()`. An event hook checks the host and the
scheme before anything is sent, so a bug (or a malicious redirect target) can never make
us call a server that is not on the allow-list.
"""

import httpx

ALLOWED_HOSTS = frozenset(
    {"api.salla.dev", "accounts.salla.sa", "generativelanguage.googleapis.com"}
)
TIMEOUT_SECONDS = 20


# Re-exported so other modules can catch network errors without importing httpx
# themselves (a test lets only this file import it).
RequestTimeout = httpx.TimeoutException
HttpError = httpx.HTTPError


class HostNotAllowed(Exception):
    """Raised before sending a request to a host or scheme we do not allow."""


def _check_request(request: httpx.Request) -> None:
    if request.url.scheme != "https":
        raise HostNotAllowed(f"Only https is allowed, got {request.url.scheme!r}.")
    if request.url.host not in ALLOWED_HOSTS:
        raise HostNotAllowed(f"Host {request.url.host!r} is not on the allow-list.")


def client(
    transport: httpx.BaseTransport | None = None, timeout: float = TIMEOUT_SECONDS
) -> httpx.Client:
    """An HTTP client limited to the allow-listed hosts. `transport` is for tests
    (httpx.MockTransport). Redirects are not followed, so a redirect cannot leave the list."""
    return httpx.Client(
        timeout=timeout,
        transport=transport,
        follow_redirects=False,
        event_hooks={"request": [_check_request]},
    )
