"""Search limits: one global daily budget (protects the free tier) and a per-account cap."""

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import MarketCheck, SearchBudgetDay


def try_spend() -> bool:
    """Use one search from today's budget. False when the budget is already used up.

    `select_for_update` locks today's row, so two requests at the same moment cannot
    both take the last search.
    """
    with transaction.atomic():
        # Make sure today's row exists, then lock it before reading the counter.
        SearchBudgetDay.objects.get_or_create(day=timezone.localdate())
        today = SearchBudgetDay.objects.select_for_update().get(day=timezone.localdate())
        if today.used >= settings.MARKET_SEARCH_DAILY_LIMIT:
            return False
        today.used += 1
        today.save(update_fields=["used"])
        return True


def remaining_today() -> int:
    """How many searches are left today (never below zero)."""
    used = (
        SearchBudgetDay.objects.filter(day=timezone.localdate())
        .values_list("used", flat=True)
        .first()
        or 0
    )
    return max(settings.MARKET_SEARCH_DAILY_LIMIT - used, 0)


def manual_checks_left(account) -> int:
    """How many manual checks this account may still start today.

    Only manual checks that ran (done or failed) count; skipped ones cost nothing.
    """
    used = MarketCheck.objects.for_account(account).filter(
        trigger="manual",
        status__in=["done", "failed"],
        started_at__date=timezone.localdate(),
    ).count()
    return max(settings.MARKET_MANUAL_PER_ACCOUNT_DAILY - used, 0)
