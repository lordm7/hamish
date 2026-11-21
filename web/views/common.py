"""Helpers shared by several views that have nothing to do with HTMX."""

from django.db import IntegrityError, transaction

from catalog.models import FeeSchedule
from web.forms import category_label


def save_or_duplicate_error(form, field, message):
    """Save a valid form; if the database refuses a duplicate, report it on `field`.

    The form already checks for duplicates, but a double-click can send two POSTs at
    once: both pass the check, and the second INSERT hits the unique constraint
    (uniq_product_sku_per_account, uniq_listing_per_channel, or, for the settings
    page's fee overrides, uniq_fee_override_per_account_channel_category). The
    savepoint from atomic() undoes the failed INSERT, and the seller sees the same
    message as the form check instead of a server error. Returns the saved object, or
    None. Each of these forms has only that one unique constraint, so an
    IntegrityError here always means that duplicate.
    """
    try:
        with transaction.atomic():
            return form.save()
    except IntegrityError:
        form.add_error(field, message)
        return None


def category_labels(channel_ids=None):
    """{(channel id, category code): name in the page's language} from the fee tables."""
    schedules = FeeSchedule.objects.exclude(category_code="")
    if channel_ids is not None:
        schedules = schedules.filter(channel_id__in=channel_ids)
    return {(s.channel_id, s.category_code): category_label(s) for s in schedules}
