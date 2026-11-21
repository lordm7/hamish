"""URLs that several modules link to (kept here so they are written once)."""

from django.urls import reverse

# The id of the settings page's "Your own fee rates" section: the HTMX swap target and
# the anchor that profit cards link to.
OVERRIDES_SECTION = "fee-overrides"


def fee_overrides_url():
    """The settings page, scrolled to the seller's own fee rates."""
    return reverse("settings") + f"#{OVERRIDES_SECTION}"
