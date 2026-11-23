"""Create two demo sellers with believable products, costs and listings.

    python -m uv run python manage.py seed_demo           # create or refresh
    python -m uv run python manage.py seed_demo --reset   # wipe the demo data first

The story (what an interviewer sees on each dashboard):

* demo-electronics@hamish.local: an electronics-accessories importer, VAT-registered,
  selling on Amazon.sa, noon and their own Salla store. Costs are paid in USD or CNY.
  The same product can be profitable on Salla and lose money on a marketplace. Its Salla
  store is "connected" (a make-believe connection, see DEMO_SALES) with 90 days of
  generated sales, so the cards show "Real sales" and one product a measured return rate.
* demo-home@hamish.local: a home-goods seller, NOT VAT-registered, selling on Salla,
  Zid, noon and in a physical shop. Not being VAT-registered, they cannot reclaim the
  15% VAT charged on marketplace fees, so that VAT is a real cost to them.

Every status (loss, thin, fees unknown, cost missing, profitable) is computed by the
real engine from the data below; nothing is forced. Prices and costs are illustrative
values for the Saudi market, not real sellers' figures.

Fees: this command runs `load_fees` first, so the fee tables come only from the
official sources in catalog/fees (*.json, see SOURCES.md); nothing here changes them.
The demo sellers' own entries, i.e. their payment-gateway rates (AccountFeeOverride)
and the fulfilment fee typed on some listings (fulfilment_fee_override, as a seller
copies it from their own FBA/FBN fee page), are illustrative DEMO values, not official
data. Each one is marked "DEMO VALUE" below.

Safe to run again: users match on email, products on (account, SKU), costs on
(product, effective_from), listings on (product, channel), overrides on
(account, channel, category). --reset deletes only the two demo accounts' products,
overrides, actual fees, the Salla connection and its order lines (scoped with
for_account), then recreates them.

Market check: both accounts are marked is_demo (they always use the fake offer provider
and the weekly job skips them). Their competitor offers come from market/demo.py and
are written straight into the database: seeding never runs a search. Every run replaces
the demo accounts' offers, checks and dismissed alerts, so the story is fresh again.

Password: the env var DEMO_PASSWORD; if it is unset, "demo12345" but only when
settings.DEBUG is True. With DEBUG off the command also needs --force (and refuses
without DEMO_PASSWORD), so nobody seeds a production database by accident.

Safety: the demo emails must belong to demo accounts. If a user with one of those
emails already exists and is not a demo account (name starting with "Demo:"), the
command refuses and changes nothing: it never takes over a real seller's login.
"""

import os
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from allauth.account.models import EmailAddress
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from accounts.models import Account, Membership
from ai.validation import domain_of, normalise_url, platform_for
from catalog.models import (
    AccountFeeOverride,
    ActualFeeSummary,
    Channel,
    Listing,
    Product,
    ProductCost,
)
from integrations.models import DEMO_MERCHANT_PREFIX, OrderLine, StoreConnection
from market.demo import DEMO_CATALOG, DEMO_CONFIRMED_URLS
from market.models import CompetitorOffer, MarketCheck, OfferPrice, PriceAlertDismissal

DEBUG_DEFAULT_PASSWORD = "demo12345"
# Every demo Account name starts with this; used to recognise our own demo accounts.
DEMO_NAME_PREFIX = "Demo:"

# Fixed dates (not "today minus N days"), so a second run on another day matches the
# same cost rows instead of adding new ones.
COST_DATE = date(2026, 9, 1)
NEWER_COST_DATE = date(2026, 10, 15)

# Exchange rates used for the demo costs (SAR per unit of currency). USD is pegged at 3.75;
# the CNY rate is an illustrative value close to the market rate.
USD = ("USD", "3.750000")
CNY = ("CNY", "0.520000")
SAR = ("SAR", "1.000000")


def cost(purchase, shipping="0", customs="0", packaging="0", currency=SAR,
         vat_inclusive=False, effective_from=COST_DATE):
    """One ProductCost row, as a dict of model field values."""
    code, rate = currency
    return {
        "purchase": Decimal(purchase),
        "inbound_shipping": Decimal(shipping),
        "customs": Decimal(customs),
        "packaging": Decimal(packaging),
        "other": Decimal("0"),
        "currency": code,
        "fx_rate_to_sar": Decimal(rate),
        "vat_inclusive": vat_inclusive,
        "effective_from": effective_from,
    }


def listing(channel, price, category="", fulfilment="", own_shipping="0", fulfilment_fee=None):
    """One Listing row. category "" = use the product's category; fulfilment "" = self-ship.

    fulfilment_fee is the seller's own number for marketplace fulfilment (e.g. the FBA fee
    from their Seller Central page); None = not entered, so the engine reports it unknown.
    """
    return {
        "channel": channel,
        "price": Decimal(price),
        "category_code": category,
        "fulfilment_method": fulfilment,
        "own_shipping": Decimal(own_shipping),
        "fulfilment_fee_override": None if fulfilment_fee is None else Decimal(fulfilment_fee),
    }


# --- The demo data ----------------------------------------------------------------------
# Category codes are real codes from catalog/fees/amazon_sa.json and noon.json. A product's
# category is its Amazon.sa code; noon listings set their own noon code.

ELECTRONICS = {
    "email": "demo-electronics@hamish.local",
    "account": {
        "name": "Demo: Electronics Accessories",
        "vat_registered": True,
        "target_margin_pct": Decimal("20"),
        "thin_margin_pct": Decimal("10"),
    },
    # DEMO VALUES: the seller's own Salla payment-gateway rate (a blended mada/card rate
    # from their own statement). Salla does not publish gateway rates, which is why our
    # table leaves the payment fee unknown and asks the seller for it.
    "overrides": [
        {"channel": "salla", "category_code": "", "payment_pct": Decimal("0.0250")},
    ],
    "products": [
        {
            "sku": "ELC-CHG20", "category_code": "consumer_electronics",
            "name_en": "USB-C Wall Charger 20W", "name_ar": "شاحن جداري USB-C بقوة 20 واط",
            "weight_g": 60, "longest_cm": "6",
            "ad_cost_per_unit": "3.00", "return_rate_pct": "3", "cost_per_return": "12",
            "costs": [cost("22.00", shipping="4.00", customs="1.50", currency=CNY)],
            "listings": [
                listing("amazon_sa", "49.00", own_shipping="14.00"),
                listing("noon", "37.00", category="other_audio_video_accessories",
                        own_shipping="12.00"),
                listing("salla", "59.00", own_shipping="10.00"),
            ],
        },
        {
            "sku": "ELC-CBL1M", "category_code": "consumer_electronics",
            "name_en": "Braided USB-C Cable 1 m", "name_ar": "كابل USB-C مضفّر 1 متر",
            "weight_g": 40, "longest_cm": "12",
            "ad_cost_per_unit": "5.00", "return_rate_pct": "4", "cost_per_return": "8",
            "costs": [cost("6.50", shipping="1.50", currency=CNY)],
            # Cheap item on FBA: the fulfilment fee alone eats most of the price.
            "listings": [
                # DEMO VALUE: seller-entered fulfilment fee, not official data
                listing("amazon_sa", "24.00", fulfilment="fba", fulfilment_fee="11.50"),
                listing("salla", "35.00", own_shipping="10.00"),
            ],
        },
        {
            "sku": "ELC-PB10K", "category_code": "consumer_electronics",
            "name_en": "Power Bank 10,000 mAh", "name_ar": "باور بانك 10,000 مللي أمبير",
            "weight_g": 230, "longest_cm": "14",
            "ad_cost_per_unit": "8.00", "return_rate_pct": "6", "cost_per_return": "25",
            # The supplier raised the price in October: the older cost stays as history.
            "costs": [
                cost("8.50", shipping="1.20", customs="0.40", currency=USD),
                cost("9.40", shipping="1.30", customs="0.45", currency=USD,
                     effective_from=NEWER_COST_DATE),
            ],
            "listings": [
                # DEMO VALUE: seller-entered fulfilment fee, not official data
                listing("amazon_sa", "99.00", fulfilment="fba", fulfilment_fee="13.00"),
                listing("noon", "79.00", category="other_audio_video_accessories",
                        own_shipping="15.00"),
                listing("salla", "115.00", own_shipping="12.00"),
            ],
        },
        {
            "sku": "ELC-EARB", "category_code": "headphones_portable_audio",
            "name_en": "Wireless Earbuds with Charging Case",
            "name_ar": "سماعات أذن لاسلكية مع علبة شحن",
            "weight_g": 120, "longest_cm": "10",
            "ad_cost_per_unit": "9.00", "return_rate_pct": "8", "cost_per_return": "20",
            "costs": [cost("14.00", shipping="1.50", customs="0.60", currency=USD)],
            "listings": [
                listing("amazon_sa", "119.00", own_shipping="15.00"),
                listing("salla", "139.00", own_shipping="12.00"),
            ],
        },
        {
            "sku": "ELC-STND", "category_code": "pc",
            "name_en": "Aluminium Laptop Stand", "name_ar": "حامل لابتوب ألمنيوم",
            "weight_g": 900, "longest_cm": "28",
            "ad_cost_per_unit": "5.00",
            "costs": [cost("48.00", shipping="9.00", customs="2.50", currency=CNY)],
            "listings": [
                listing("amazon_sa", "129.00", own_shipping="18.00"),
                # Sent to noon's warehouse (FBN), but the seller has not entered noon's
                # fulfilment fee yet: our tables do not hold FBN fees, so it is unknown.
                listing("noon", "125.00", category="other_pc_accessories", fulfilment="fbn"),
                listing("salla", "149.00", own_shipping="15.00"),
            ],
        },
        {
            "sku": "ELC-HUB7", "category_code": "pc",
            "name_en": "USB-C Hub 7-in-1", "name_ar": "موزع USB-C سباعي المنافذ",
            "weight_g": 110, "longest_cm": "12",
            "ad_cost_per_unit": "6.00", "return_rate_pct": "4", "cost_per_return": "15",
            "costs": [cost("11.00", shipping="1.00", customs="0.50", currency=USD)],
            "listings": [
                listing("amazon_sa", "139.00", own_shipping="15.00"),
                # DEMO VALUE: seller-entered fulfilment fee, not official data
                listing("noon", "135.00", category="other_pc_accessories", fulfilment="fbn",
                        fulfilment_fee="9.00"),
                listing("salla", "149.00", own_shipping="12.00"),
            ],
        },
        {
            "sku": "ELC-SSD1T", "category_code": "pc",
            "name_en": "Portable SSD 1 TB", "name_ar": "قرص SSD محمول 1 تيرابايت",
            "weight_g": 80, "longest_cm": "11",
            "ad_cost_per_unit": "12.00", "return_rate_pct": "3", "cost_per_return": "30",
            "costs": [cost("56.00", shipping="2.00", customs="2.00", currency=USD)],
            # A big-ticket item on a low commission: the margin is still thin.
            "listings": [
                listing("amazon_sa", "319.00", own_shipping="15.00"),
                # DEMO VALUE: seller-entered fulfilment fee, not official data
                listing("noon", "309.00", category="other_storage", fulfilment="fbn",
                        fulfilment_fee="10.00"),
            ],
        },
        {
            "sku": "ELC-KBM", "category_code": "pc",
            "name_en": "Wireless Keyboard and Mouse Set",
            "name_ar": "طقم لوحة مفاتيح وماوس لاسلكي",
            "weight_g": 750, "longest_cm": "45",
            "ad_cost_per_unit": "6.00", "return_rate_pct": "5", "cost_per_return": "20",
            "costs": [cost("62.00", shipping="10.00", customs="3.00", currency=CNY)],
            "listings": [
                listing("amazon_sa", "89.00", own_shipping="20.00"),
                listing("salla", "119.00", own_shipping="15.00"),
            ],
        },
        {
            "sku": "ELC-STRAP", "category_code": "consumer_electronics",
            "name_en": "Silicone Smartwatch Strap", "name_ar": "سوار سيليكون للساعة الذكية",
            "weight_g": 30, "longest_cm": "22",
            "ad_cost_per_unit": "2.00",
            "costs": [cost("5.00", shipping="1.00", currency=CNY)],
            "listings": [
                listing("noon", "39.00", category="wearable_accessories", own_shipping="10.00"),
                listing("salla", "45.00", own_shipping="10.00"),
            ],
        },
        {
            # New arrival: listed already, but the supplier invoice is not in yet.
            "sku": "ELC-MOUNT", "category_code": "automotive",
            "name_en": "Magnetic Car Phone Mount", "name_ar": "حامل جوال مغناطيسي للسيارة",
            "weight_g": 90, "longest_cm": "9",
            "costs": [],
            "listings": [
                listing("amazon_sa", "59.00", own_shipping="14.00"),
                listing("salla", "69.00", own_shipping="10.00"),
            ],
        },
    ],
}

HOME = {
    "email": "demo-home@hamish.local",
    "account": {
        "name": "Demo: Home Goods",
        "vat_registered": False,
        "target_margin_pct": Decimal("25"),
        "thin_margin_pct": Decimal("12"),
    },
    # DEMO VALUES: the seller's own gateway rates, typed in from their Salla and Zid
    # statements. Our tables leave these unknown because neither platform publishes a
    # single rate for every plan and card (see catalog/fees/SOURCES.md).
    "overrides": [
        {"channel": "salla", "category_code": "", "payment_pct": Decimal("0.0250")},
        {"channel": "zid", "category_code": "", "referral_pct": Decimal("0"),
         "payment_pct": Decimal("0.0230"), "fixed_fee": Decimal("1.00")},
    ],
    "products": [
        {
            "sku": "HOM-MUG4", "category_code": "kitchen",
            "name_en": "Ceramic Coffee Mug Set (4 pieces)",
            "name_ar": "طقم أكواب قهوة سيراميك (4 قطع)",
            "weight_g": 1400, "longest_cm": "25",
            "ad_cost_per_unit": "4.00", "return_rate_pct": "5", "cost_per_return": "18",
            "costs": [cost("38.00", shipping="6.00", customs="2.00", packaging="3.00",
                           currency=CNY)],
            "listings": [
                listing("salla", "79.00", own_shipping="18.00"),
                listing("zid", "79.00", own_shipping="18.00"),
                listing("physical", "85.00"),
                listing("noon", "69.00", category="home_kitchen_decor", own_shipping="20.00"),
            ],
        },
        {
            "sku": "HOM-DALLAH", "category_code": "kitchen",
            "name_en": "Arabic Coffee Thermos Flask 1 L",
            "name_ar": "ترمس قهوة عربية 1 لتر",
            "weight_g": 650, "longest_cm": "30",
            "ad_cost_per_unit": "5.00", "return_rate_pct": "3", "cost_per_return": "20",
            "costs": [cost("42.00", packaging="2.00", vat_inclusive=True)],
            "listings": [
                listing("salla", "99.00", own_shipping="18.00"),
                listing("physical", "95.00"),
                listing("noon", "89.00", category="home_kitchen_decor", fulfilment="fbn"),
            ],
        },
        {
            "sku": "HOM-CUSH", "category_code": "home",
            "name_en": "Velvet Cushion Cover 45 cm", "name_ar": "غطاء وسادة مخمل 45 سم",
            "weight_g": 200, "longest_cm": "45",
            "ad_cost_per_unit": "3.00", "return_rate_pct": "6", "cost_per_return": "15",
            "costs": [cost("9.00", shipping="2.00", packaging="1.00", currency=CNY)],
            "listings": [
                listing("salla", "39.00", own_shipping="18.00"),
                listing("zid", "32.00", own_shipping="18.00"),
                listing("physical", "35.00"),
            ],
        },
        {
            "sku": "HOM-INC", "category_code": "home",
            "name_en": "Ceramic Incense Burner", "name_ar": "مبخرة سيراميك",
            "weight_g": 700, "longest_cm": "20",
            "ad_cost_per_unit": "4.00", "return_rate_pct": "4", "cost_per_return": "15",
            "costs": [cost("28.00", packaging="3.00", vat_inclusive=True)],
            "listings": [
                listing("salla", "89.00", own_shipping="18.00"),
                listing("zid", "89.00", own_shipping="18.00"),
                listing("physical", "79.00"),
            ],
        },
        {
            "sku": "HOM-TRAY", "category_code": "home",
            "name_en": "Wooden Serving Tray", "name_ar": "صينية تقديم خشبية",
            "weight_g": 1100, "longest_cm": "40",
            "ad_cost_per_unit": "6.00", "return_rate_pct": "5", "cost_per_return": "25",
            "costs": [cost("32.00", shipping="7.00", customs="2.00", currency=CNY)],
            "listings": [
                listing("salla", "69.00", own_shipping="22.00"),
                listing("noon", "59.00", category="home_kitchen_decor", own_shipping="25.00"),
                listing("physical", "75.00"),
            ],
        },
        {
            "sku": "HOM-CNDL", "category_code": "home",
            "name_en": "Oud Scented Candle", "name_ar": "شمعة معطّرة برائحة العود",
            "weight_g": 350, "longest_cm": "10",
            "ad_cost_per_unit": "3.00", "return_rate_pct": "2", "cost_per_return": "10",
            "costs": [cost("14.00", packaging="2.00", vat_inclusive=True)],
            "listings": [
                listing("salla", "59.00", own_shipping="18.00"),
                listing("zid", "59.00", own_shipping="18.00"),
                listing("physical", "55.00"),
                listing("noon", "45.00", category="home_kitchen_decor", own_shipping="20.00"),
            ],
        },
        {
            "sku": "HOM-TOWEL", "category_code": "home",
            "name_en": "Cotton Bath Towel Set", "name_ar": "طقم مناشف حمام قطن",
            "weight_g": 1500, "longest_cm": "35",
            "ad_cost_per_unit": "5.00", "return_rate_pct": "4", "cost_per_return": "20",
            "costs": [cost("45.00", shipping="8.00", customs="3.00", currency=CNY)],
            "listings": [
                listing("salla", "89.00", own_shipping="22.00"),
                listing("zid", "85.00", own_shipping="22.00"),
                listing("physical", "95.00"),
            ],
        },
        {
            "sku": "HOM-JARS", "category_code": "kitchen",
            "name_en": "Glass Storage Jar Set (3 pieces)",
            "name_ar": "طقم برطمانات تخزين زجاجية (3 قطع)",
            "weight_g": 1800, "longest_cm": "22",
            "ad_cost_per_unit": "4.00", "return_rate_pct": "7", "cost_per_return": "25",
            "costs": [cost("30.00", shipping="9.00", customs="2.00", currency=CNY)],
            "listings": [
                listing("salla", "69.00", own_shipping="22.00"),
                listing("physical", "69.00"),
                listing("noon", "65.00", category="home_kitchen_decor", fulfilment="fbn"),
            ],
        },
        {
            # New arrival: listed already, but the supplier invoice is not in yet.
            "sku": "HOM-LAMP", "category_code": "home",
            "name_en": "Bedside Table Lamp", "name_ar": "أباجورة سرير",
            "weight_g": 1200, "longest_cm": "38",
            "costs": [],
            "listings": [
                listing("salla", "129.00", own_shipping="22.00"),
                listing("noon", "119.00", category="home_kitchen_decor", own_shipping="25.00"),
            ],
        },
    ],
}

# The electronics seller's make-believe Salla connection. The merchant id starts with
# DEMO_MERCHANT_PREFIX, which makes sync_stores and sync_store skip it: there is no real
# store behind it, so no network call is ever made. The tokens are not real.
DEMO_CONNECTION = {
    "merchant_id": DEMO_MERCHANT_PREFIX + "0000",
    "store_name": "Demo store (generated sales, not a real Salla store)",
    "access_token": "DEMO-not-a-real-token",
    "refresh_token": "DEMO-not-a-real-token",
    "scopes": "offline_access",
    "status": "active",
}

# DEMO VALUES: generated sales for the Salla listings, per SKU: (every N days one order,
# refund every Mth order). The first two sell enough units in 90 days for a measured
# return rate (20 units needed); the third stays below it, so the card keeps the seller's
# own rate. Prices are the Salla shelf prices above (VAT included).
DEMO_SALES = {
    "ELC-CHG20": {"price": "59.00", "every_days": 3, "refund_every": 8},
    "ELC-PB10K": {"price": "115.00", "every_days": 4, "refund_every": 7},
    "ELC-EARB": {"price": "139.00", "every_days": 9, "refund_every": 5},
}
SALES_DAYS = 90

SELLERS = [ELECTRONICS, HOME]
DEMO_EMAILS = [seller["email"] for seller in SELLERS]

# Product fields given as strings above that the model stores as Decimal.
DECIMAL_PRODUCT_FIELDS = ("longest_cm", "ad_cost_per_unit", "return_rate_pct", "cost_per_return")


class Command(BaseCommand):
    help = "Create (or refresh) the two demo sellers. --reset wipes their data first."

    def add_arguments(self, parser):
        parser.add_argument(
            "--reset", action="store_true",
            help="delete the demo accounts' products, overrides and actual fees first",
        )
        parser.add_argument(
            "--force", action="store_true",
            help="required when DEBUG is off (e.g. a staging server), with DEMO_PASSWORD",
        )

    def handle(self, *args, **options):
        # All checks run before anything is written.
        password = self._password(options["force"])
        self._check_demo_users_are_ours()
        with transaction.atomic():
            # Our verified fee tables: never invented here (idempotent, safe to repeat).
            call_command("load_fees", stdout=self.stdout)
            for seller in SELLERS:
                account = self._seller(seller, password)
                if options["reset"]:
                    self._wipe(account)
                self._fill(account, seller)
                self.stdout.write(f"Demo seller {seller['email']} ready.")
        self.stdout.write(self.style.SUCCESS("Demo data seeded."))

    def _password(self, force):
        if not settings.DEBUG and not force:
            raise CommandError(
                "DEBUG is off: seeding demo users here needs --force (and DEMO_PASSWORD)."
            )
        password = os.environ.get("DEMO_PASSWORD")
        if password:
            return password
        if settings.DEBUG:
            return DEBUG_DEFAULT_PASSWORD
        raise CommandError(
            "Set the DEMO_PASSWORD environment variable. The default demo password is "
            "only allowed when DEBUG is True."
        )

    def _check_demo_users_are_ours(self):
        """Refuse if a demo email already belongs to a user who is not a demo seller.

        A user counts as ours only if their email is one of the two demo emails AND
        their account's name starts with "Demo:". Anything else (no membership, or a
        real shop's account) is someone else's login, which we must never take over.
        """
        User = get_user_model()
        for email in DEMO_EMAILS:
            # By username (how we create them) or by email (an allauth signup with the
            # same address gets a generated username).
            users = User.objects.filter(
                Q(username=email) | Q(email__iexact=email) | Q(emailaddress__email__iexact=email)
            ).distinct()
            for user in users:
                membership = (
                    Membership.objects.select_related("account").filter(user=user).first()
                )
                if membership is None or not membership.account.name.startswith(
                    DEMO_NAME_PREFIX
                ):
                    raise CommandError(
                        f"The user {email} already exists and is not a demo account. "
                        "Nothing was changed."
                    )

    def _seller(self, seller, password):
        """The demo user (verified email, so allauth lets them log in) and their Account."""
        email = seller["email"]
        User = get_user_model()
        user, _ = User.objects.get_or_create(username=email, defaults={"email": email})
        user.email = email
        user.set_password(password)
        user.save()
        EmailAddress.objects.update_or_create(
            user=user, email=email, defaults={"verified": True, "primary": True}
        )
        membership = Membership.objects.select_related("account").filter(user=user).first()
        if membership is None:
            # is_demo: the fake market provider only, and no weekly checks or emails.
            account = Account.objects.create(**seller["account"], is_demo=True)
            Membership.objects.create(user=user, account=account, role="owner")
        else:
            account = membership.account
            for field, value in seller["account"].items():
                setattr(account, field, value)
            account.is_demo = True
            account.save()
        return account

    def _wipe(self, account):
        """Delete this demo account's seller data. Scoped: other accounts are never read.

        Deleting a product also deletes its costs, listings and actual fees (CASCADE).
        """
        Product.objects.for_account(account).delete()
        AccountFeeOverride.objects.for_account(account).delete()
        ActualFeeSummary.objects.for_account(account).delete()
        OrderLine.objects.for_account(account).delete()  # product delete only unlinks them
        StoreConnection.objects.for_account(account).delete()

    def _fill(self, account, seller):
        channels = {channel.code: channel for channel in Channel.objects.all()}
        for override in seller["overrides"]:
            values = dict(override)
            channel = channels[values.pop("channel")]
            category_code = values.pop("category_code")
            AccountFeeOverride.objects.for_account(account).update_or_create(
                account=account, channel=channel, category_code=category_code,
                defaults=values,
            )
        for data in seller["products"]:
            data = dict(data)
            costs = data.pop("costs")
            listings = data.pop("listings")
            sku = data.pop("sku")
            for field in DECIMAL_PRODUCT_FIELDS:
                if field in data:
                    data[field] = Decimal(data[field])
            product, _ = Product.objects.for_account(account).update_or_create(
                account=account, sku=sku, defaults=data,
            )
            for values in costs:
                values = dict(values)
                ProductCost.objects.for_account(account).update_or_create(
                    account=account, product=product,
                    effective_from=values.pop("effective_from"), defaults=values,
                )
            for values in listings:
                values = dict(values)
                Listing.objects.for_account(account).update_or_create(
                    account=account, product=product, channel=channels[values.pop("channel")],
                    defaults=values,
                )
        if seller is ELECTRONICS:
            self._fill_salla_demo(account, channels["salla"])
        self._fill_market_demo(account)

    def _fill_salla_demo(self, account, salla):
        """The make-believe Salla connection and 90 days of generated, non-PII order lines.

        Dates count back from today, so the sales are always recent. Lines match on their
        order id (fixed per product and day offset), so a second run updates, not adds.
        """
        StoreConnection.objects.for_account(account).update_or_create(
            account=account, provider="salla",
            defaults={**DEMO_CONNECTION, "last_sync_at": timezone.now(), "last_error": ""},
        )
        today = timezone.localdate()
        for sku, plan in DEMO_SALES.items():
            product = Product.objects.for_account(account).get(sku=sku)
            # Prices on order lines are without VAT; the card adds the 15% back.
            unit_ex_vat = (Decimal(plan["price"]) / Decimal("1.15")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP)
            for number, offset in enumerate(range(0, SALES_DAYS, plan["every_days"]), start=1):
                refunded = number % plan["refund_every"] == 0
                quantity = 2 if number % 5 == 0 and not refunded else 1
                order_id = f"DEMO-{sku}-{offset:03d}"
                OrderLine.objects.for_account(account).update_or_create(
                    account=account, provider="salla",
                    external_order_id=order_id, external_item_id=order_id + "-1",
                    defaults={
                        "product": product, "channel": salla,
                        "ordered_on": today - timedelta(days=offset),
                        "status": "refunded" if refunded else "completed",
                        "quantity": quantity,
                        "refunded_quantity": quantity if refunded else 0,
                        "unit_price_ex_vat": unit_ex_vat,
                    },
                )

    def _fill_market_demo(self, account):
        """Competitor offers from market.demo, written directly: no search is ever run.

        Old demo offers, checks and dismissed alerts are deleted first (scoped to this
        demo account), so every run tells the same story with fresh "last seen" dates.
        Each seeded product gets one successful "fake" MarketCheck, like a real run.
        """
        CompetitorOffer.objects.for_account(account).delete()  # price history goes too
        MarketCheck.objects.for_account(account).delete()
        PriceAlertDismissal.objects.for_account(account).delete()
        now = timezone.now()
        products = Product.objects.for_account(account).filter(name_en__in=DEMO_CATALOG)
        for product in products:
            offers = DEMO_CATALOG[product.name_en]
            for found in offers:
                url = normalise_url(found.url)
                offer = CompetitorOffer.objects.create(
                    account=account, product=product, url=url, domain=domain_of(url),
                    platform=platform_for(domain_of(url)), store_name=found.store_name,
                    title=found.title, latest_price=found.price, last_seen=now,
                    status="confirmed" if url in DEMO_CONFIRMED_URLS else "pending",
                )
                OfferPrice.objects.create(
                    account=account, offer=offer, price=found.price, seen_at=now)
            MarketCheck.objects.create(
                account=account, product=product, trigger="weekly", status="done",
                started_at=now, finished_at=now, provider="fake", model="fake-1",
                found=len(offers), kept=len(offers),
            )
