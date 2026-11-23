"""The daily market-check job (scheduled by .github/workflows/market-checks.yml).

    manage.py run_market_checks [--limit N] [--account ID] [--summaries]

Checks the products that are due (market.selection.weekly_queue), at most --limit of
them (default: the searches left in today's shared budget). It stops as soon as a check
comes back "skipped_budget": the budget is spent, so the rest would be skipped too.
One failing product never stops the others (like sync_stores).
Accounts with no search provider (production before a real one is configured) are
skipped: the fake provider never writes made-up offers into real sellers' accounts.

Demo accounts are not in that queue. Instead their demo products are refreshed with the
fixed demo offers (fake provider: no network, no budget, not counted in --limit), so a
deployed demo never goes stale.
With --summaries it then sends the weekly summary emails (Sundays, with --limit 0).
"""

from django.core.management.base import BaseCommand
from django.utils import timezone

from market.budget import remaining_today
from market.emails import send_weekly_summaries
from market.selection import demo_refresh_queue, weekly_queue
from market.services import run_check


class Command(BaseCommand):
    help = "Run the weekly market check for the products that are due."

    def add_arguments(self, parser):
        parser.add_argument(
            "--limit", type=int, default=None,
            help="Check at most this many products (default: searches left today).",
        )
        parser.add_argument("--account", type=int, help="Only this account id.")
        parser.add_argument(
            "--summaries", action="store_true",
            help="Send the weekly summary emails after checking.",
        )

    def handle(self, *args, limit=None, account=None, summaries=False, **options):
        today = timezone.localdate()
        if limit is None:
            limit = remaining_today()

        # 1. Demo accounts: refresh their fixed demo offers (free, never the budget).
        refreshed = 0
        for product in demo_refresh_queue(today, account_id=account):
            try:
                run_check(product, "weekly")
                refreshed += 1
            except Exception as error:  # noqa: BLE001 - one product never stops the others
                self._report(product, error)
        self.stdout.write(f"Refreshed {refreshed} demo product(s).")

        # 2. Real sellers: the due products, fair across accounts, within the budget.
        checked = failed = skipped = 0
        for product in weekly_queue(today, limit, account_id=account):
            try:
                check = run_check(product, "weekly")
            except Exception as error:  # noqa: BLE001 - one product never stops the others
                failed += 1
                self._report(product, error)
                continue
            if check.status == "skipped_budget":
                skipped += 1
                break  # the shared daily budget is used up: stop for today
            if check.status == "failed":
                failed += 1
            else:
                checked += 1
        self.stdout.write(
            f"Checked {checked} product(s), {failed} failed, {skipped} skipped (budget)."
        )

        if summaries:
            sent, not_sent = send_weekly_summaries(today)
            self.stdout.write(f"Sent {sent} weekly summary email(s), {not_sent} failed.")

    def _report(self, product, error):
        """Ids and the error type only: no product names or seller data in the logs."""
        self.stderr.write(
            f"Product {product.pk} (account {product.account_id}): {type(error).__name__}")
