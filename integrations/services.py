"""Sales figures from synced order lines. Everything is scoped to one account."""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import DecimalField, ExpressionWrapper, F, Sum

from integrations.models import OrderLine
from pricing.money import q

VAT_FACTOR = Decimal("1.15")
# Below this many units a measured return rate is noise, so the seller's own rate is used.
MIN_UNITS_FOR_ACTUAL_RETURN_RATE = 20
RETURN_RATE_WINDOW_DAYS = 90
# Cancelled orders and orders still being processed ("pending") count no units.
COUNTED_STATUSES = ("completed", "refunded")
# Channels whose orders we sync (a listing on any other channel has no order lines).
ORDER_CHANNELS = {"salla"}


@dataclass(frozen=True)
class SalesSummary:
    units: int
    refunded_units: int
    revenue_ex_vat: Decimal
    avg_price_vat_incl: Decimal | None
    orders: int

    @property
    def net_units(self):
        """Units sold and not refunded."""
        return self.units - self.refunded_units


def _totals(account, product, channel, since: date) -> dict:
    """One aggregate query: units, refunded units and revenue of the counted lines."""
    lines = OrderLine.objects.for_account(account).filter(
        product=product, channel=channel, ordered_on__gte=since, status__in=COUNTED_STATUSES)
    # Revenue: (price - discount) per unit, for the units that were not refunded.
    revenue = ExpressionWrapper(
        (F("unit_price_ex_vat") - F("unit_discount_ex_vat"))
        * (F("quantity") - F("refunded_quantity")),
        output_field=DecimalField(max_digits=18, decimal_places=2))
    return lines.aggregate(units=Sum("quantity"), refunded=Sum("refunded_quantity"),
                           revenue=Sum(revenue))


def sales_summary(account, product, channel, since: date) -> SalesSummary:
    totals = _totals(account, product, channel, since)
    units = totals["units"] or 0
    refunded = totals["refunded"] or 0
    revenue_ex_vat = q(totals["revenue"] or Decimal("0"))
    kept = units - refunded
    avg = q(revenue_ex_vat / kept * VAT_FACTOR) if kept > 0 else None
    orders = 0  # no units means no counted lines: skip the second query
    if units:
        orders = (OrderLine.objects.for_account(account)
                  .filter(product=product, channel=channel, ordered_on__gte=since,
                          status__in=COUNTED_STATUSES)
                  .values("external_order_id").distinct().count())
    return SalesSummary(units, refunded, revenue_ex_vat, avg, orders)


def actual_return_rate(account, product, channel, on: date) -> Decimal | None:
    """Refunded units as a % of sold units over the 90 days before `on`; None when there
    are fewer than 20 units to judge from (or the channel has no synced orders)."""
    if channel.code not in ORDER_CHANNELS:
        return None  # no query for channels that never have order data
    totals = _totals(account, product, channel, on - timedelta(days=RETURN_RATE_WINDOW_DAYS))
    units = totals["units"] or 0
    if units < MIN_UNITS_FOR_ACTUAL_RETURN_RATE:
        return None
    return min(q(Decimal(totals["refunded"] or 0) / units * 100), Decimal("100"))


def return_counts(account, product, channel, on: date) -> tuple[int, int]:
    """(refunded units, sold units) over the same 90-day window as actual_return_rate,
    for the card's "N of M units returned" line."""
    totals = _totals(account, product, channel, on - timedelta(days=RETURN_RATE_WINDOW_DAYS))
    return totals["refunded"] or 0, totals["units"] or 0
