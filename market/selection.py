"""Which products the weekly job checks, and in what order.

Used only by the `run_market_checks` management command, so the queries here are
deliberately unscoped (they walk every account). Each product is then checked inside its
own account by `run_check`; nothing is ever pooled across accounts.
"""

from datetime import date, timedelta
from itertools import zip_longest

from allauth.account.models import EmailAddress
from django.db.models import Exists, Max, OuterRef, Q
from django.utils import timezone

from accounts.models import Account, Membership
from catalog.models import Listing, Product

from .demo import DEMO_CATALOG
from .models import RECHECK_DAYS
from .providers import market_available, query_for

# A seller who has not logged in for this long is not worth a search.
ACTIVE_LOGIN_DAYS = 60


def eligible_accounts():
    """Accounts the weekly job works for: real (not demo), reachable and active.

    Reachable = a member with a verified email; active = a member who logged in within
    ACTIVE_LOGIN_DAYS. (They may be two different members of the same account.)
    """
    login_cutoff = timezone.now() - timedelta(days=ACTIVE_LOGIN_DAYS)
    verified_users = EmailAddress.objects.filter(verified=True).values("user_id")
    with_verified_email = Membership.objects.filter(user_id__in=verified_users).values(
        "account_id")
    recently_active = Membership.objects.filter(user__last_login__gte=login_cutoff).values(
        "account_id")
    return Account.objects.filter(
        is_demo=False, pk__in=with_verified_email).filter(pk__in=recently_active)


def _due(products, today: date):
    """Narrow a Product queryset to listed products whose last successful check is too old.

    Each product carries `last_done` (datetime of its newest "done" check, or None).
    Only "done" checks count: a failed or skipped check leaves the product due.
    """
    due_before = today - timedelta(days=RECHECK_DAYS)
    has_listing = Listing.objects.unscoped().filter(product=OuterRef("pk"))
    return (
        products.filter(Exists(has_listing))
        .annotate(last_done=Max(
            "market_checks__started_at", filter=Q(market_checks__status="done")))
        # Checked exactly RECHECK_DAYS ago counts as due (same weekday next week).
        .filter(Q(last_done__isnull=True) | Q(last_done__date__lte=due_before))
        .select_related("account")
        .order_by("account_id", "pk")
    )


def due_products(today: date, account_id: int | None = None) -> list[Product]:
    """Due products of eligible accounts that can run a market check at all.

    Accounts with no search provider (production before a real provider is configured,
    see providers.provider_for) are left out: there is nothing to run for them.
    """
    accounts = eligible_accounts()
    if account_id is not None:
        accounts = accounts.filter(pk=account_id)
    products = _due(Product.objects.unscoped().filter(account__in=accounts), today)
    return [product for product in products if market_available(product.account)]


def demo_refresh_queue(today: date, account_id: int | None = None) -> list[Product]:
    """Demo products whose demo offers are due for a refresh.

    A refresh runs the fake provider with the fixed DEMO_CATALOG offers (no network, no
    budget), so "last seen" moves forward and the demo verdicts never go stale, while
    the prices (the demo story) stay the same. Only products in DEMO_CATALOG: any other
    product would get generated offers that are not part of the story.
    """
    products = Product.objects.unscoped().filter(
        account__is_demo=True, name_en__in=list(DEMO_CATALOG))
    if account_id is not None:
        products = products.filter(account_id=account_id)
    return list(_due(products, today))


def _priority(product: Product):
    """Sort key inside one account: products with identifiers first (a brand, model
    number or barcode finds the right offers far more often than a name alone), then
    the oldest check first, never-checked before everything else."""
    has_ids = query_for(product).has_identifiers()
    never_checked = product.last_done is None
    return (not has_ids, not never_checked, product.last_done or timezone.now())


def weekly_queue(today: date, limit: int, account_id: int | None = None) -> list[Product]:
    """The products to check today, at most `limit`, fair across accounts.

    Accounts take turns (round-robin: A's first, B's first, A's second, ...), so one
    seller with a big catalogue cannot use up the shared daily budget alone.
    """
    if limit <= 0:
        return []
    by_account: dict[int, list[Product]] = {}
    for product in due_products(today, account_id):
        by_account.setdefault(product.account_id, []).append(product)
    # sorted() is stable: equal keys keep the query's order (by product id).
    turns = [sorted(products, key=_priority) for products in by_account.values()]

    queue = []
    for round_ in zip_longest(*turns):  # round_ = one product from each account
        queue.extend(product for product in round_ if product is not None)
    return queue[:limit]
