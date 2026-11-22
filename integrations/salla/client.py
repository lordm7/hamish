"""A read-only Salla API client.

It has GET methods only: no create, update or delete exists, so the app cannot change
anything in the seller's store (a test checks this). Salla's API lives at
https://api.salla.dev/admin/v2/ and answers lists as {"data": [...], "pagination":
{"currentPage": 1, "totalPages": 3}}.

* 429 (too many requests): wait `Retry-After` seconds (at most 60) and try again, up to
  3 retries. The waiting function is injectable so tests do not really sleep.
* 401 (token rejected): refresh the token once and repeat the request.
"""

import time
from datetime import date

from integrations.http import client as allowlisted_client
from integrations.models import StoreConnection
from integrations.salla import oauth

API_BASE = "https://api.salla.dev/admin/v2"
MAX_RETRIES = 3
MAX_WAIT_SECONDS = 60


class SallaApiError(Exception):
    """Salla answered with an error we cannot recover from."""


class SallaClient:
    def __init__(self, connection: StoreConnection, http=None, sleeper=time.sleep):
        self._http = http or allowlisted_client()
        self._sleep = sleeper
        # Refresh first if the access token is about to expire.
        self.connection = oauth.refresh_if_needed(connection.pk, http=self._http)
        if self.connection.status != "active":
            raise SallaApiError("The Salla connection needs to be reconnected.")

    # --- The read-only API -------------------------------------------------------------

    def list_products(self, page: int = 1) -> tuple[list[dict], int | None]:
        """One page of products and the next page number (None on the last page)."""
        return self._get_page("/products", {"page": page})

    def get_product(self, product_id: str) -> dict:
        return self._get(f"/products/{product_id}")["data"]

    def list_orders(self, page: int = 1,
                    from_date: date | None = None) -> tuple[list[dict], int | None]:
        params = {"page": page}
        if from_date is not None:
            params["from_date"] = from_date.isoformat()
        return self._get_page("/orders", params)

    def get_order(self, order_id: str) -> dict:
        return self._get(f"/orders/{order_id}")["data"]

    # --- Plumbing ----------------------------------------------------------------------

    def _get_page(self, path: str, params: dict) -> tuple[list[dict], int | None]:
        body = self._get(path, params)
        pagination = body.get("pagination") or {}
        current = pagination.get("currentPage", params.get("page", 1))
        total = pagination.get("totalPages", current)
        return body.get("data", []), (current + 1 if current < total else None)

    def _get(self, path: str, params: dict | None = None) -> dict:
        refreshed = False
        rate_limited = 0
        while True:
            response = self._http.get(
                API_BASE + path, params=params,
                headers={"Authorization": f"Bearer {self.connection.access_token}",
                         "Accept": "application/json"},
            )
            if response.status_code == 429 and rate_limited < MAX_RETRIES:
                rate_limited += 1
                self._sleep(self._wait_seconds(response))
                continue
            if response.status_code == 401 and not refreshed:
                refreshed = True
                self.connection = oauth.refresh_if_needed(
                    self.connection.pk, http=self._http, force=True)
                if self.connection.status != "active":
                    raise SallaApiError("The Salla connection needs to be reconnected.")
                continue
            if response.status_code != 200:
                raise SallaApiError(f"Salla answered {response.status_code} for {path}.")
            return response.json()

    @staticmethod
    def _wait_seconds(response) -> float:
        try:
            wait = float(response.headers.get("Retry-After", "1"))
        except ValueError:
            wait = 1.0
        return min(max(wait, 0), MAX_WAIT_SECONDS)
