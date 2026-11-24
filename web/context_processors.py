"""Template context for the signed-in app frame (the sidebar in partials/sidebar.html)."""

from django.utils.functional import SimpleLazyObject


def app_frame(request):
    """`salla_connected`: does the seller's account have an active Salla connection?

    Lazy, so the query runs only when a template actually reads it (the sidebar), and
    anonymous visitors (request.account is None) get no query at all.
    """
    account = getattr(request, "account", None)
    if account is None:
        return {"salla_connected": False}

    def connected():
        from integrations.models import StoreConnection

        return (StoreConnection.objects.for_account(account)
                .filter(provider="salla", status="active").exists())

    return {"salla_connected": SimpleLazyObject(connected)}
