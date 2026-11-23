"""The weekly market summary email (sent on Sundays by `run_market_checks --summaries`).

Plain text, in Arabic (the site's default language), with counts only: no competitor
links and no prices, so the email shows nothing the seller cannot see on the Market page.
"""

import logging
from collections import Counter

from allauth.account.models import EmailAddress
from django.conf import settings
from django.core.mail import send_mail
from django.db.models import Prefetch
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import translation

from accounts.models import Account
from catalog.models import Listing, ProductCost

from .models import CompetitorOffer
from .services import _alert_listings, verdicts_for_rows

VERDICT_KINDS = ("best", "cheaper", "squeezed", "losing", "nodata")

logger = logging.getLogger(__name__)


def weekly_summary(account, today) -> dict:
    """How many listings got each verdict, plus active alerts and pending matches.

    `alerts` counts listings with an ACTIVE alert (a dismissed alert does not count
    until the competitor gets cheaper again); `pending` counts offers to confirm.
    """
    listings = (
        Listing.objects.for_account(account)
        .select_related("product", "channel", "account")
        # All costs of each product, so product.cost_on() needs no query of its own.
        .prefetch_related(Prefetch("product__costs",
                                   queryset=ProductCost.objects.for_account(account)))
    )
    kinds = Counter(v.kind for v in verdicts_for_rows(account, listings, today).values())
    summary = {kind: kinds[kind] for kind in VERDICT_KINDS}
    summary["alerts"] = len(_alert_listings(account, today))
    summary["pending"] = CompetitorOffer.objects.for_account(account).filter(
        status="pending").count()
    return summary


def _recipients(account) -> list[str]:
    """The verified email addresses of the account's owner(s)."""
    return sorted(set(
        EmailAddress.objects.filter(
            verified=True, user__membership__account=account, user__membership__role="owner",
        ).values_list("email", flat=True)
    ))


def market_page_url() -> str:
    """Absolute link to the Market page (in the current language, e.g. /ar/market/)."""
    return settings.SITE_URL.rstrip("/") + reverse("market")


def send_weekly_summaries(today) -> tuple[int, int]:
    """Email every opted-in real account that has news. Returns (sent, failed).

    News = at least one active price alert or one offer waiting for confirmation;
    a quiet week sends nothing. One account's failure (a bad address, the email
    service down) never stops the others; it is logged with the account id only.
    """
    sent = failed = 0
    accounts = Account.objects.filter(market_email=True, is_demo=False).order_by("pk")
    for account in accounts:
        recipients = _recipients(account)
        if not recipients:
            continue  # nobody verified to send to
        try:
            summary = weekly_summary(account, today)
            if not (summary["alerts"] or summary["pending"]):
                continue
            _send_summary(account, summary, recipients)
            sent += 1
        except Exception as error:  # noqa: BLE001 - one account never stops the others
            failed += 1
            # The account id and error type only: an SMTP error can quote the address.
            logger.error("Weekly market email failed for account %s: %s",
                         account.pk, type(error).__name__)
    return sent, failed


def _send_summary(account, summary, recipients) -> None:
    """Render and send one account's weekly email."""
    # The email is in the site's default language (Arabic), whatever language the
    # command itself runs in.
    with translation.override(settings.LANGUAGE_CODE):
        context = {"account": account, "summary": summary, "url": market_page_url()}
        # A subject must be one line: join the template's lines.
        subject = " ".join(render_to_string(
            "market/email/weekly_summary_subject.txt", context).split())
        body = render_to_string("market/email/weekly_summary.txt", context)
    send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, recipients)

