"""Forms for products, costs, listings, the calculators and the account settings.

Security rules every form here follows:
  * The account and the product are NEVER form fields. The view builds the instance with
    `account=request.account` (and the product it looked up with get_owned_or_404) before
    the form sees any POST data, so a seller cannot point a row at another account.
  * Forms whose choices or checks read seller data take `account=` and query only
    through `.for_account(account)`.

Money inputs use MoneyField, which understands what Saudi sellers actually type:
Arabic-Indic digits ("٤٠"), the Arabic decimal mark ("٩٩٫٥") and thousands separators
("1,234.50"). Amounts are plain text inputs (not type="number"), because number inputs
reject Arabic digits and commas in most browsers.
"""

from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from accounts.models import Account
from catalog.models import (
    AccountFeeOverride,
    Channel,
    FeeSchedule,
    Listing,
    Product,
    ProductCost,
    in_current_language,
)
from pricing.money import parse_money

ZERO = Decimal("0")

def clean_fx_rate(form, cleaned, field):
    """The exchange rate rule shared by the cost form and the public calculator.

    Call it from a form's clean(). `field` is the rate field's name ("fx_rate_to_sar"
    or "fx_rate"); the currency is always in the "currency" field.
      * SAR: riyals are riyals, so the rate is always 1. Whatever was typed in the rate
        box (even text that is not a number) is ignored, including its error.
      * Any other currency: a rate above 0 is required.
    """
    currency = cleaned.get("currency")
    rate = cleaned.get(field)
    if currency == "SAR":
        form._errors.pop(field, None)
        cleaned[field] = Decimal("1")
    elif currency and field not in form.errors and (rate is None or rate <= 0):
        form.add_error(
            field,
            _("Enter the exchange rate to SAR: how many riyals one %(currency)s costs.")
            % {"currency": currency},
        )


# Duplicate messages, shared by the form checks and by the views, which show the same
# text when a double-submit slips past the form check and the database refuses the row.
DUPLICATE_SKU = _("You already have a product with this SKU.")
DUPLICATE_CHANNEL = _("This product is already listed on that channel.")

# Currencies sellers commonly buy stock in. SAR first: it needs no exchange rate.
CURRENCY_CHOICES = [
    ("SAR", _("SAR (Saudi riyal)")),
    ("USD", _("USD (US dollar)")),
    ("CNY", _("CNY (Chinese yuan)")),
    ("AED", _("AED (UAE dirham)")),
    ("EUR", _("EUR (euro)")),
    ("GBP", _("GBP (British pound)")),
    ("TRY", _("TRY (Turkish lira)")),
]

# Fulfilment methods the fee tables know about, and the channel each belongs to.
# Blank = the seller ships the order themselves (or the channel has only one method).
FULFILMENT_CHOICES = [
    ("", _("I ship it myself")),
    ("fba", _("Fulfilled by Amazon (FBA)")),
    ("fbn", _("Fulfilled by noon (FBN)")),
    ("fbp", _("Fulfilled by partner, noon (FBP)")),
]
FULFILMENT_CHANNEL = {"fba": "amazon_sa", "fbn": "noon", "fbp": "noon"}


# --- Fields -----------------------------------------------------------------------------


class MoneyField(forms.DecimalField):
    """A DecimalField that accepts Arabic digits and thousands separators.

    to_python() turns the typed text into a Decimal with pricing.money.parse_money; the
    normal DecimalField checks (max digits, decimal places) then run as usual.
    Negative amounts are refused, because parse_money only accepts plain numbers.
    """

    widget = forms.TextInput
    default_error_messages = {"invalid": _("Enter an amount like 99.50")}

    def to_python(self, value):
        if value in self.empty_values:
            return None
        if isinstance(value, Decimal):
            return value
        try:
            return parse_money(str(value))
        except ValueError:
            raise ValidationError(self.error_messages["invalid"], code="invalid") from None

    def widget_attrs(self, widget):
        # inputmode="decimal" shows the number pad on phones; .input-money keeps the
        # digits left-to-right and aligned to the end, also on Arabic pages.
        attrs = super().widget_attrs(widget)
        attrs.update({"inputmode": "decimal", "class": "input-money", "autocomplete": "off"})
        return attrs


class ChannelChoiceField(forms.ModelChoiceField):
    """Channel picker that explains WHY a channel was refused.

    The choices leave out channels the product is already listed on. A plain
    ModelChoiceField would then answer a duplicate with the vague "Select a valid
    choice"; this one says the product is already on that channel.
    """

    taken_ids: frozenset = frozenset()  # set by ListingForm.__init__

    def label_from_instance(self, obj):
        return obj.display_name

    def to_python(self, value):
        try:
            return super().to_python(value)
        except ValidationError:
            if str(value) in {str(pk) for pk in self.taken_ids}:
                raise ValidationError(DUPLICATE_CHANNEL, code="taken") from None
            raise


def category_choices(channel_code=None, keep="", default_label=None):
    """Categories from our verified fee tables, as <optgroup>s per channel.

    FeeSchedule is global data (no seller rows), so no account scoping is needed.
    `keep` is the current value: it stays selectable even if it is not in a fee table
    (for example a code that came from a store import), so editing never loses it.
    """
    schedules = FeeSchedule.objects.exclude(category_code="").select_related("channel")
    if channel_code:
        schedules = schedules.filter(channel__code=channel_code)
    groups = {}  # channel display name -> {code: label in the page's language}
    for schedule in schedules.order_by("channel_id", "category_name_en", "category_code"):
        options = groups.setdefault(schedule.channel.display_name, {})
        options.setdefault(schedule.category_code, category_label(schedule))
    choices = [("", default_label or _("Channel default category"))]
    choices += [(name, list(options.items())) for name, options in groups.items()]
    known = {code for options in groups.values() for code in options}
    if keep and keep not in known:
        choices.append((keep, keep))
    return choices


def category_label(schedule):
    """A FeeSchedule's category name in the page's language (else the other, else the code)."""
    name = in_current_language(schedule.category_name_ar, schedule.category_name_en)
    return name or schedule.category_code


def _style_widgets(form):
    """Selects get the design-system .select class (text inputs are styled by .field)."""
    for field in form.fields.values():
        if isinstance(field.widget, forms.Select):
            field.widget.attrs.setdefault("class", "select")


# --- Product ----------------------------------------------------------------------------


class ProductQuickForm(forms.Form):
    """The quick way to add a product: name, SKU, and the channels it sells on.

    A channel is one row with a selling price. A price typed in means "sold here", so
    there is no separate tick box. Amazon and noon each have an optional ID field (the
    ASIN and the noon SKU), because those are the codes a seller looks for first.
    Everything else (weight, brand, ads, returns) is on the product's edit page.

    Needs `account`: SKUs are unique per account, so the duplicate check is here.
    """

    name_en = forms.CharField(label=_("Name in English"), max_length=200, required=False)
    name_ar = forms.CharField(label=_("Name in Arabic"), max_length=200, required=False)
    sku = forms.CharField(label=_("SKU"), max_length=64,
                          error_messages={"required": _("Enter a SKU.")},
                          help_text=_("Your own code for this product. It must be unique."))

    def __init__(self, *args, account, **kwargs):
        super().__init__(*args, **kwargs)
        self.account = account
        # (channel code, short name for the field names, whether the channel has an ID field)
        self.channel_codes = [("amazon_sa", "amazon", True), ("noon", "noon", True),
                              ("salla", "salla", False), ("physical", "shop", False)]
        labels = {c.code: c.display_name for c in Channel.objects.filter(
            code__in=[code for code, _short, _id in self.channel_codes])}
        self.channel_rows = []
        for code, short, has_id in self.channel_codes:
            self.fields[f"{short}_price"] = MoneyField(
                label=_("Selling price, incl. VAT (SAR)"), required=False)
            if has_id:
                id_label = _("Amazon ASIN") if short == "amazon" else _("noon SKU")
                max_length = 20 if short == "amazon" else 64
                self.fields[f"{short}_id"] = forms.CharField(
                    label=id_label, max_length=max_length, required=False)
            # Bound fields, so the template can render each channel's row directly.
            self.channel_rows.append({
                "code": code,
                "label": labels.get(code, code),
                "price": self[f"{short}_price"],
                "id": self[f"{short}_id"] if has_id else None,
            })

    def clean_sku(self):
        sku = self.cleaned_data["sku"].strip()
        if not sku:
            raise ValidationError(_("Enter a SKU."))
        if Product.objects.for_account(self.account).filter(sku=sku).exists():
            raise ValidationError(DUPLICATE_SKU)
        return sku

    def clean(self):
        cleaned = super().clean()
        has_name = (cleaned.get("name_en") or "").strip() or (cleaned.get("name_ar") or "").strip()
        if not has_name:
            self.add_error("name_en", _("Enter an English or an Arabic name."))
        for row in self.channel_rows:
            name = row["price"].name
            price = cleaned.get(name)
            if price is not None and price <= 0:
                self.add_error(name, _("The price must be more than 0."))
        return cleaned

    def listing_prices(self):
        """{channel code: price} for each channel that got a price."""
        return {
            row["code"]: self.cleaned_data[row["price"].name]
            for row in self.channel_rows
            if self.cleaned_data.get(row["price"].name) is not None
        }

    def product_values(self):
        """The product's text fields, ready for catalog.services.create_product()."""
        data = self.cleaned_data
        return {
            "name_en": data["name_en"].strip(),
            "name_ar": data["name_ar"].strip(),
            "sku": data["sku"],
            "asin": (data.get("amazon_id") or "").strip().upper(),
            "noon_sku": (data.get("noon_id") or "").strip(),
        }


class ProductImportForm(forms.Form):
    """The file for a product import. Size and type are checked here; the reading is in
    catalog.importing, and the seller still confirms the preview before anything is saved."""

    file = forms.FileField(label=_("Product list"))

    def clean_file(self):
        from catalog.importing import ALLOWED_EXTENSIONS, MAX_FILE_BYTES

        upload = self.cleaned_data["file"]
        if upload.size > MAX_FILE_BYTES:
            raise ValidationError(_("The file is larger than 2 MB. Split it into smaller files."))
        if not upload.name.lower().endswith(ALLOWED_EXTENSIONS):
            raise ValidationError(_("Upload an Excel (.xlsx), CSV or PDF file."))
        return upload


class ProductForm(forms.ModelForm):
    """Create or edit a product. `account` is required (SKU uniqueness is per account)."""

    category_code = forms.ChoiceField(
        label=_("Category"), required=False,
        help_text=_("Used to pick the referral fee. A listing can choose its own category."),
    )

    class Meta:
        model = Product
        fields = [
            "name_ar", "name_en", "sku", "barcode", "brand", "model_number", "category_code",
            "weight_g", "longest_cm", "asin", "noon_sku",
            "ad_cost_per_unit", "return_rate_pct", "cost_per_return",
        ]
        labels = {
            "name_ar": _("Name in Arabic"),
            "name_en": _("Name in English"),
            "sku": _("SKU"),
            "barcode": _("Barcode"),
            "brand": _("Brand"),
            "model_number": _("Model number"),
            "weight_g": _("Weight (grams)"),
            "longest_cm": _("Longest side (cm)"),
            "asin": _("Amazon ASIN"),
            "noon_sku": _("noon SKU"),
            "ad_cost_per_unit": _("Ad spend per unit sold (SAR)"),
            "return_rate_pct": _("Return rate (%)"),
            "cost_per_return": _("Cost of one return (SAR)"),
        }
        help_texts = {
            "name_ar": _("Fill in at least one of the two names."),
            "sku": _("Your own stock code. Each SKU can be used once."),
            "weight_g": _("Packed weight. Used for fulfilment fee size bands."),
            "longest_cm": _("Packed size. Used for fulfilment fee size bands."),
            "ad_cost_per_unit": _("Your average advertising cost for each unit you sell."),
            "return_rate_pct": _("Out of every 100 units sold, how many come back."),
            "cost_per_return": _("What one return costs you: shipping, repacking, damage."),
        }
        field_classes = {
            "ad_cost_per_unit": MoneyField,
            "return_rate_pct": MoneyField,
            "cost_per_return": MoneyField,
            "longest_cm": MoneyField,
        }
        widgets = {
            "name_ar": forms.TextInput(attrs={"dir": "rtl", "lang": "ar"}),
            "name_en": forms.TextInput(attrs={"dir": "ltr", "lang": "en"}),
            # Text, not type="number": number inputs refuse Arabic digits in most browsers.
            "weight_g": forms.TextInput(attrs={"inputmode": "numeric", "class": "input-money"}),
            "sku": forms.TextInput(attrs={"dir": "ltr"}),
            "barcode": forms.TextInput(attrs={"dir": "ltr", "inputmode": "numeric"}),
            "model_number": forms.TextInput(attrs={"dir": "ltr"}),
            "asin": forms.TextInput(attrs={"dir": "ltr"}),
            "noon_sku": forms.TextInput(attrs={"dir": "ltr"}),
        }

    def __init__(self, *args, account, **kwargs):
        super().__init__(*args, **kwargs)
        self.account = account
        self.fields["category_code"].choices = category_choices(keep=self.instance.category_code)
        self.fields["return_rate_pct"].error_messages["invalid"] = _("Enter a percentage like 5")
        self.fields["longest_cm"].error_messages["invalid"] = _("Enter a size like 12.5")
        # The ads/returns amounts default to 0 in the model; a blank input also means 0.
        for name in ("ad_cost_per_unit", "return_rate_pct", "cost_per_return"):
            self.fields[name].required = False
        _style_widgets(self)

    def clean_sku(self):
        """SKUs are unique per account. Checked here because `account` is not a form
        field, so Django's own constraint check skips this rule (it would only fail
        later, at save, as a database error)."""
        sku = self.cleaned_data["sku"].strip()
        if sku:
            clash = Product.objects.for_account(self.account).filter(sku=sku)
            if self.instance.pk:
                clash = clash.exclude(pk=self.instance.pk)
            if clash.exists():
                raise ValidationError(DUPLICATE_SKU)
        return sku

    def clean(self):
        cleaned = super().clean()
        # The model's check constraint says the same; reporting it on the name field
        # puts the message next to the input instead of at the top of the form.
        names = [cleaned.get("name_ar", ""), cleaned.get("name_en", "")]
        name_errors = "name_ar" in self.errors or "name_en" in self.errors
        if not name_errors and not any(name.strip() for name in names):
            self.add_error("name_ar", _("Enter an English or an Arabic name."))
        for name in ("ad_cost_per_unit", "return_rate_pct", "cost_per_return"):
            if cleaned.get(name) is None and name not in self.errors:
                cleaned[name] = ZERO
        if (cleaned.get("return_rate_pct") or ZERO) > 100:
            self.add_error("return_rate_pct", _("The return rate cannot be more than 100%."))
        return cleaned


# --- Cost -------------------------------------------------------------------------------


class ProductCostForm(forms.ModelForm):
    """A new dated cost for a product. Old costs are kept: a new price is a new row."""

    currency = forms.ChoiceField(label=_("Currency"), choices=CURRENCY_CHOICES, initial="SAR")

    class Meta:
        model = ProductCost
        fields = [
            "purchase", "inbound_shipping", "customs", "packaging", "other",
            "currency", "fx_rate_to_sar", "vat_inclusive", "effective_from",
        ]
        labels = {
            "purchase": _("Purchase price per unit"),
            "inbound_shipping": _("Shipping to you, per unit"),
            "customs": _("Customs and duties, per unit"),
            "packaging": _("Packaging, per unit"),
            "other": _("Other costs, per unit"),
            "fx_rate_to_sar": _("Exchange rate to SAR"),
            "vat_inclusive": _("These amounts include 15% VAT"),
            "effective_from": _("Applies from"),
        }
        help_texts = {
            "fx_rate_to_sar": _("Riyals for one unit of the currency, e.g. 3.75 for USD. "
                                "Leave empty for SAR."),
            "vat_inclusive": _("Tick this if your supplier's prices already include VAT."),
            "effective_from": _("Sales from this date use this cost. Older costs are kept."),
        }
        field_classes = {
            "purchase": MoneyField,
            "inbound_shipping": MoneyField,
            "customs": MoneyField,
            "packaging": MoneyField,
            "other": MoneyField,
            "fx_rate_to_sar": MoneyField,
        }
        widgets = {"effective_from": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}

    # Parts that may be left empty (they then count as 0). The purchase price is required.
    OPTIONAL_PARTS = ("inbound_shipping", "customs", "packaging", "other")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in self.OPTIONAL_PARTS:
            self.fields[name].required = False
        self.fields["fx_rate_to_sar"].required = False
        self.fields["fx_rate_to_sar"].error_messages["invalid"] = _("Enter a rate like 3.75")
        if not self.instance.pk and not self.is_bound:
            self.initial["effective_from"] = timezone.localdate()
            self.initial["fx_rate_to_sar"] = None  # an empty box, not "1.000000"
        _style_widgets(self)

    def clean(self):
        cleaned = super().clean()
        for name in self.OPTIONAL_PARTS:
            if cleaned.get(name) is None and name not in self.errors:
                cleaned[name] = ZERO

        clean_fx_rate(self, cleaned, "fx_rate_to_sar")
        return cleaned


# --- Listing ----------------------------------------------------------------------------


class ListingForm(forms.ModelForm):
    """One product on one channel. Needs `account` and `product` (from the view).

    The channel choices leave out channels this product already has (except the
    listing's own channel when editing), so a product is never listed twice on one channel.
    """

    channel = ChannelChoiceField(label=_("Channel"), queryset=Channel.objects.none())
    fulfilment_method = forms.ChoiceField(
        label=_("Fulfilment"), choices=FULFILMENT_CHOICES, required=False,
    )
    category_code = forms.ChoiceField(
        label=_("Category on this channel"), required=False,
        help_text=_("Leave as channel default to use the product's category."),
    )

    class Meta:
        model = Listing
        fields = [
            "channel", "price", "fulfilment_method", "category_code",
            "own_shipping", "fulfilment_fee_override",
        ]
        labels = {
            "price": _("Selling price, incl. VAT (SAR)"),
            "own_shipping": _("Shipping you pay per order (SAR)"),
            "fulfilment_fee_override": _("Your own fulfilment fee (SAR)"),
        }
        help_texts = {
            "price": _("The price the customer pays, with 15% VAT included."),
            "fulfilment_fee_override": _("Optional. Leave empty to use the channel's fee table."),
            # Empty = not entered yet (the profit then shows "at most" when you ship it).
            "own_shipping": _("If you ship the order yourself, what one order costs you to "
                              "ship. Enter 0 if the customer pays for shipping."),
        }
        field_classes = {
            "price": MoneyField,
            "own_shipping": MoneyField,
            "fulfilment_fee_override": MoneyField,
        }

    def __init__(self, *args, account, product, **kwargs):
        super().__init__(*args, **kwargs)
        self.account = account
        self.product = product

        # Channels this product is already on (read only through this account's rows).
        taken = Listing.objects.for_account(account).filter(product=product)
        if self.instance.pk:
            taken = taken.exclude(pk=self.instance.pk)  # editing keeps its own channel
        taken_ids = set(taken.values_list("channel_id", flat=True))
        channel_field = self.fields["channel"]
        channel_field.queryset = Channel.objects.exclude(pk__in=taken_ids)
        channel_field.taken_ids = taken_ids
        channel_field.empty_label = _("Choose a channel")

        self.fields["category_code"].choices = category_choices(keep=self.instance.category_code)
        self.fields["own_shipping"].required = False
        _style_widgets(self)

    @property
    def has_free_channels(self):
        """False when the product is already listed on every channel."""
        return self.fields["channel"].queryset.exists()

    def clean(self):
        cleaned = super().clean()
        channel = cleaned.get("channel")
        price = cleaned.get("price")
        if price is not None and price <= 0:
            self.add_error("price", _("Enter a price above zero."))
        if channel is None:
            return cleaned  # the channel field already shows its own error

        method = cleaned.get("fulfilment_method", "")
        if method and FULFILMENT_CHANNEL.get(method) != channel.code:
            self.add_error("fulfilment_method",
                           _("This fulfilment method is not offered on %(channel)s.")
                           % {"channel": channel.display_name})

        category = cleaned.get("category_code", "")
        if category and category != self.instance.category_code:
            in_table = FeeSchedule.objects.filter(channel=channel, category_code=category)
            if not in_table.exists():
                self.add_error("category_code",
                               _("This category is not in the %(channel)s fee table.")
                               % {"channel": channel.display_name})
        return cleaned


# --- Target price -----------------------------------------------------------------------

TARGET_KIND_CHOICES = [
    ("margin_pct", _("Margin %")),
    ("profit_sar", _("Profit in SAR")),
]


MARGIN_INVALID = _("Enter a margin like 20")

# What VAT registration changes. Shared by the public calculator and the account
# settings, so both explain it in the same words.
VAT_REGISTERED_LABEL = _("I am VAT-registered with ZATCA")
VAT_REGISTERED_HELP = _(
    "Registration is required above SAR 375,000 of sales a year, so many new sellers are "
    "not registered. Registered: 15% of your price goes to ZATCA, but you reclaim the VAT "
    "on fees. Not registered: you keep the whole price, but the VAT on fees is a cost."
)


class TargetForm(forms.Form):
    """"What price do I need?": a target margin (%) or a profit per sale (SAR).

    Not a ModelForm: nothing is saved. The view hands the cleaned values to
    catalog.services.listing_target_price(). MoneyField accepts Arabic digits here too.
    """

    kind = forms.ChoiceField(label=_("Target"), choices=TARGET_KIND_CHOICES)
    value = MoneyField(label=_("Value"), max_digits=12, decimal_places=2)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style_widgets(self)

    def clean(self):
        cleaned = super().clean()
        # MoneyField's error talks about money ("Enter an amount like 99.50"); for a
        # margin target say what a margin looks like instead.
        if cleaned.get("kind") == "margin_pct" and "value" in self.errors:
            self.errors["value"] = self.error_class([MARGIN_INVALID])
        return cleaned


# --- Public calculator ------------------------------------------------------------------

# Marketplace fulfilment per channel: what "Marketplace fulfilment (FBA / FBN)" means on
# each marketplace (the fee tables' method codes, see FULFILMENT_CHOICES above).
MARKETPLACE_FULFILMENT = {"amazon_sa": "fba", "noon": "fbn"}

PUBLIC_FULFILMENT_CHOICES = [
    ("self", _("I ship it myself")),
    ("marketplace", _("Marketplace fulfilment (FBA / FBN)")),
]

# The channel the calculator opens with: the most common first marketplace for beginners.
DEFAULT_CHANNEL = "amazon_sa"


def public_channels():
    """Every channel a beginner can pick: all of them except the catch-all "other"."""
    return Channel.objects.exclude(code="other").order_by("id")


def channel_category_choices(channel_code, default_label=None):
    """The categories of ONE channel's fee tables, sorted by name in the page's language.

    The first choice ("") is the channel's default row, which covers every category the
    table does not list by name (`default_label` renames it, e.g. "All categories" for a
    fee override). FeeSchedule is global data: no account scoping needed.
    """
    schedules = (FeeSchedule.objects.filter(channel__code=channel_code)
                 .exclude(category_code="").order_by("category_code"))
    options = {}
    for schedule in schedules:
        options.setdefault(schedule.category_code, category_label(schedule))
    named = sorted(options.items(), key=lambda option: str(option[1]).casefold())
    return [("", default_label or _("Any other category (channel default)")), *named]


class PublicCalculatorForm(forms.Form):
    """The public "what's really left from one sale?" calculator. Nothing is saved.

    Not a ModelForm and no account: the view hands the cleaned values straight to
    resolve_fees(account=None, ...) and the engine.

    The category list depends on the channel. The hidden field `category_channel`
    remembers which channel the category list on the page was built for. When the
    seller picks another channel, the two differ: the old category cannot belong to the
    new channel, so it is reset to the channel default (not reported as an error) and
    `channel_changed` tells the view to send the new category list.
    """

    # What the product costs (any currency; converted to SAR for the engine).
    purchase = MoneyField(label=_("Purchase price per unit"), max_digits=12, decimal_places=2)
    currency = forms.ChoiceField(label=_("Currency"), choices=CURRENCY_CHOICES)
    fx_rate = MoneyField(
        label=_("Exchange rate to SAR"), max_digits=12, decimal_places=6, required=False,
        help_text=_("Only for other currencies: riyals for one unit, e.g. 3.75 for USD."),
    )
    # Short labels (they sit three in a row); the page says they are per unit.
    inbound_shipping = MoneyField(label=_("Shipping to you"), max_digits=12,
                                  decimal_places=2, required=False)
    customs = MoneyField(label=_("Customs"), max_digits=12, decimal_places=2,
                         required=False)
    packaging = MoneyField(label=_("Packaging"), max_digits=12, decimal_places=2,
                           required=False)
    costs_include_vat = forms.BooleanField(
        label=_("These costs include 15% VAT"), required=False,
        help_text=_("VAT-registered? Tick this if your supplier's prices include VAT; we'll "
                    "take the VAT out. Not registered? Enter what you pay."),
    )

    # Where it sells.
    channel = forms.ModelChoiceField(label=_("Where do you sell it?"),
                                     queryset=Channel.objects.none(), to_field_name="code",
                                     empty_label=None)
    category_channel = forms.CharField(widget=forms.HiddenInput, required=False)
    category = forms.ChoiceField(
        label=_("Category"), required=False,
        help_text=_("Marketplaces charge a different referral fee per category."),
    )
    fulfilment = forms.ChoiceField(label=_("Who delivers the order?"),
                                   choices=PUBLIC_FULFILMENT_CHOICES, required=False,
                                   widget=forms.RadioSelect)
    fulfilment_fee = MoneyField(
        label=_("Fulfilment fee per order (SAR)"), max_digits=12, decimal_places=2,
        required=False,
        help_text=_("From the marketplace's fee page, without VAT. We don't have the FBA / "
                    "FBN fee tables yet: leave it empty and the profit shows as “at most”."),
    )

    # The sale.
    price = MoneyField(label=_("Selling price, incl. VAT (SAR)"), max_digits=12,
                       decimal_places=2,
                       help_text=_("What the customer pays, with 15% VAT included."))
    vat_registered = forms.BooleanField(
        label=VAT_REGISTERED_LABEL, required=False, help_text=VAT_REGISTERED_HELP,
    )

    # More costs (optional, collapsed on the page).
    own_shipping = MoneyField(label=_("Shipping you pay per order (SAR)"), max_digits=12,
                              decimal_places=2, required=False)
    ad_cost_per_unit = MoneyField(label=_("Ad spend per unit sold (SAR)"), max_digits=12,
                                  decimal_places=2, required=False)
    return_rate_pct = MoneyField(
        label=_("Return rate (%)"), max_digits=5, decimal_places=2, required=False,
        help_text=_("Out of every 100 units sold, how many come back."),
    )
    cost_per_return = MoneyField(
        label=_("Cost of one return (SAR)"), max_digits=12, decimal_places=2, required=False,
        help_text=_("What one return costs you: shipping, repacking, damage."),
    )

    # Target (optional).
    target_margin = MoneyField(
        label=_("Target margin (%)"), max_digits=5, decimal_places=2, required=False,
        help_text=_("Optional: the lowest price that reaches this margin."),
    )

    # Optional amounts that count as 0 when left empty.
    ZERO_IF_EMPTY = ("inbound_shipping", "customs", "packaging", "own_shipping",
                     "ad_cost_per_unit", "return_rate_pct", "cost_per_return")
    # The fields inside the collapsed "More costs" panel.
    CHECKBOXES = ("costs_include_vat", "vat_registered")
    MORE_DETAILS = ("fx_rate", "inbound_shipping", "customs", "packaging", "costs_include_vat",
                    "vat_registered", "own_shipping", "ad_cost_per_unit", "return_rate_pct",
                    "cost_per_return", "target_margin")

    def __init__(self, data=None, *, seller_vat_registered=None, **kwargs):
        # seller_vat_registered: a signed-in seller's VAT setting, to start from (not for POSTs).
        initial = {"currency": "SAR", "channel": DEFAULT_CHANNEL,
                   "category_channel": DEFAULT_CHANNEL, "fulfilment": "self"}
        if seller_vat_registered is not None:
            initial["vat_registered"] = seller_vat_registered
        self.channel_changed = False
        if data is not None:
            data = data.copy()  # request.POST is read-only
            channel_code = data.get("channel", "")
            if data.get("category_channel", "") != channel_code:
                # A new channel: its categories are different (see the class docstring).
                self.channel_changed = True
                data["category"] = ""
                data["category_channel"] = channel_code
        else:
            channel_code = DEFAULT_CHANNEL
        super().__init__(data, initial=initial, **kwargs)

        self.fields["channel"].queryset = public_channels()
        self.fields["channel"].label_from_instance = lambda channel: channel.display_name
        self.fields["category"].choices = channel_category_choices(channel_code)
        self.fields["return_rate_pct"].error_messages["invalid"] = _("Enter a percentage like 5")
        self.fields["fx_rate"].error_messages["invalid"] = _("Enter a rate like 3.75")
        self.fields["target_margin"].error_messages["invalid"] = MARGIN_INVALID
        _style_widgets(self)

    @property
    def is_marketplace(self):
        """True when the chosen channel offers marketplace fulfilment (Amazon.sa, noon)."""
        return self["channel"].value() in MARKETPLACE_FULFILMENT

    @property
    def more_details_open(self):
        """Open "More details" only when the seller typed something there, or a field failed.

        Defaults do not count (a fresh page stays closed), and the two checkboxes do not
        count either: a seller's VAT setting is a default, not something they entered.
        """
        if self.errors and any(self[name].errors for name in self.MORE_DETAILS):
            return True
        if not self.is_bound:
            return False
        typed = [name for name in self.MORE_DETAILS if name not in self.CHECKBOXES]
        return any(self[name].value() for name in typed)

    @property
    def has_unreadable_input(self):
        """True when some entry is not just missing but wrong (e.g. "abc" as a price)."""
        return any(error.code != "required"
                   for errors in self.errors.as_data().values() for error in errors)

    def clean(self):
        cleaned = super().clean()
        for name in self.ZERO_IF_EMPTY:
            if cleaned.get(name) is None and name not in self.errors:
                cleaned[name] = ZERO

        price = cleaned.get("price")
        if price is not None and price <= 0:
            self.add_error("price", _("Enter a price above zero."))
        if (cleaned.get("return_rate_pct") or ZERO) > 100:
            self.add_error("return_rate_pct", _("The return rate cannot be more than 100%."))

        # The same exchange rate rule (and messages) as ProductCostForm.
        clean_fx_rate(self, cleaned, "fx_rate")

        # Marketplace fulfilment only exists on marketplaces; anywhere else the seller
        # ships it (or hands it over in the shop), so the fee box is ignored there.
        channel = cleaned.get("channel")
        method = ""
        if channel is not None and cleaned.get("fulfilment") == "marketplace":
            method = MARKETPLACE_FULFILMENT.get(channel.code, "")
        cleaned["fulfilment_method"] = method  # "fba", "fbn" or "" (ships it themselves)
        if not method:
            cleaned["fulfilment_fee"] = None
        return cleaned


# --- Account settings -------------------------------------------------------------------

# The margins are percentages with 2 decimals (Account: max_digits=5). 100% and more is
# not a margin a seller can reach on a sale (fees and VAT come first), so the top is 99.99.
MAX_MARGIN = Decimal("99.99")
MARGIN_RANGE = _("Enter a margin from 0 to 99.99")


def plain_decimal(value):
    """A Decimal without trailing zeros (25.00 -> 25, 2.5000 -> 2.5), for form inputs.

    normalize() alone would turn 20 into "2E+1"; the "f" format writes it out again.
    """
    if value is None:
        return None
    return Decimal(f"{Decimal(value).normalize():f}")


class AccountSettingsForm(forms.ModelForm):
    """The seller's account settings: name, VAT registration and the two margin lines.

    The view always passes `instance=request.account`, so a POST can only ever change the
    seller's own account (the id is never read from the form).
    """

    class Meta:
        model = Account
        fields = ["name", "vat_registered", "target_margin_pct", "thin_margin_pct",
                  "market_email"]
        labels = {
            "name": _("Business name"),
            "vat_registered": VAT_REGISTERED_LABEL,
            "target_margin_pct": _("Target margin (%)"),
            "thin_margin_pct": _("Thin-margin line (%)"),
            "market_email": _("Weekly market email"),
        }
        help_texts = {
            # The long registration explanation sits in a fold-out under the field
            # (settings.html shows AccountSettingsForm.vat_explainer).
            "vat_registered": _("Changing it updates every profit figure in Hamish."),
            "target_margin_pct": _("The margin you aim for. The “what price do I need?” "
                                   "calculator on each product starts here."),
            "thin_margin_pct": _("Profitable sales below this margin are marked "
                                 "“Thin margin”."),
            "market_email": _("A short weekly email when competitor prices need your "
                              "attention. Your own prices and costs are never sent anywhere."),
        }
        field_classes = {"target_margin_pct": MoneyField, "thin_margin_pct": MoneyField}

    # Shown in a fold-out under the VAT checkbox on the settings page.
    vat_explainer = VAT_REGISTERED_HELP

    MARGINS = ("target_margin_pct", "thin_margin_pct")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in self.MARGINS:
            field = self.fields[name]
            field.error_messages["invalid"] = MARGIN_INVALID
            # Too many digits (e.g. 1000) gets the same plain message as 100.
            for code in ("max_digits", "max_whole_digits", "max_decimal_places"):
                field.error_messages[code] = MARGIN_RANGE
            if not self.is_bound:
                self.initial[name] = plain_decimal(self.initial.get(name))  # "20", not "20.00"

    def clean(self):
        cleaned = super().clean()
        for name in self.MARGINS:
            value = cleaned.get(name)
            if value is not None and not ZERO <= value <= MAX_MARGIN:
                self.add_error(name, MARGIN_RANGE)
        target, thin = cleaned.get("target_margin_pct"), cleaned.get("thin_margin_pct")
        if target is not None and thin is not None and thin > target \
                and "thin_margin_pct" not in self.errors:
            self.add_error("thin_margin_pct",
                           _("The thin-margin line cannot be above your target margin."))
        return cleaned


# --- Fee overrides ----------------------------------------------------------------------

DUPLICATE_OVERRIDE = _("You already have your own rates for this channel and category.")
PERCENT_INVALID = _("Enter a percentage like 2.5")
PERCENT_RANGE = _("Enter a percentage from 0 to 99.99")


class PercentField(MoneyField):
    """A percentage as the seller types it (2.5 means 2.5%), with Arabic digits allowed.

    0 to 99.99, at most 2 decimals: the database keeps fractions with 4 decimals
    (0.0250), so 2 decimals of a percent is exactly what fits. Optional (blank = use the
    fee table). Negative numbers are refused by MoneyField already.
    """

    default_error_messages = {
        "invalid": PERCENT_INVALID,
        "max_digits": PERCENT_RANGE,
        "max_whole_digits": PERCENT_RANGE,
        "max_decimal_places": PERCENT_RANGE,
    }

    def __init__(self, **kwargs):
        super().__init__(max_digits=4, decimal_places=2, required=False, **kwargs)


class FeeOverrideForm(forms.ModelForm):
    """The seller's own fee rates for a channel (and optionally one category).

    Percentages convert both ways here: the seller types 2.5 (percent), the database
    stores 0.025 (a fraction, like the fee tables and the engine), and an existing row
    shows 2.5 again. Needs `account` (from the view) for the duplicate check; the view
    also sets the instance's account, so it is never taken from POST.

    The category list depends on the channel: only the categories in that channel's fee
    tables, plus "All categories" (blank = the whole channel). Without a channel yet (a
    page without JavaScript), every channel's categories are listed in groups; the
    posted channel then decides which of them is valid.
    """

    channel = forms.ModelChoiceField(label=_("Channel"), queryset=Channel.objects.none())
    category_code = forms.ChoiceField(
        label=_("Category"), required=False,
        help_text=_("Empty boxes fall back to your “All categories” rates, then to the "
                    "fee table."),
    )
    referral_pct = PercentField(label=_("Referral fee (%)"))
    payment_pct = PercentField(label=_("Payment fee (%)"),
                               help_text=_("For example your payment gateway's rate."))
    fixed_fee = MoneyField(label=_("Fixed fee per order (SAR)"), max_digits=10,
                           decimal_places=2, required=False)

    class Meta:
        model = AccountFeeOverride
        fields = ["channel", "category_code", "referral_pct", "payment_pct", "fixed_fee"]

    PERCENTS = ("referral_pct", "payment_pct")
    FEES = ("referral_pct", "payment_pct", "fixed_fee")

    def __init__(self, *args, account, **kwargs):
        super().__init__(*args, **kwargs)
        self.account = account
        channel_field = self.fields["channel"]
        channel_field.queryset = Channel.objects.order_by("id")  # global data, not owned
        channel_field.label_from_instance = lambda channel: channel.display_name
        channel_field.empty_label = _("Choose a channel")

        chosen = self._chosen_channel()
        all_label = _("All categories")
        if chosen is not None:
            choices = channel_category_choices(chosen.code, default_label=all_label)
        else:
            choices = category_choices(default_label=all_label)
        self.fields["category_code"].choices = choices

        if self.instance.pk and not self.is_bound:
            # Stored fractions back to the percents the seller typed (0.025 -> 2.5).
            for name in self.PERCENTS:
                value = getattr(self.instance, name)
                self.initial[name] = plain_decimal(value * 100) if value is not None else None
        _style_widgets(self)

    def _chosen_channel(self):
        """The channel the category list is for: posted, else initial, else the instance's."""
        if self.is_bound:
            value = self.data.get(self.add_prefix("channel"))
        else:
            value = self.initial.get("channel") or self.instance.channel_id
        if isinstance(value, Channel):
            return value
        if not str(value or "").isdigit():
            return None
        return Channel.objects.filter(pk=value).first()

    def clean(self):
        cleaned = super().clean()
        for name in self.PERCENTS:
            value = cleaned.get(name)
            if value is not None:
                cleaned[name] = value / 100  # 2.5 (%) -> 0.025 (fraction)
        fee_errors = any(name in self.errors for name in self.FEES)
        if not fee_errors and all(cleaned.get(name) is None for name in self.FEES):
            raise ValidationError(_("Enter at least one fee"), code="no_fee")
        if (cleaned.get("channel") is not None and "category_code" not in self.errors
                and self.is_duplicate(cleaned)):
            self.add_error("category_code", DUPLICATE_OVERRIDE)
        return cleaned

    def is_duplicate(self, cleaned):
        """Does this account already have rates for this channel and category?

        Checked here because `account` is not a form field, so Django's own check of the
        unique constraint skips it. A double-submit can still slip past this check; the
        view then catches the database error (save_or_duplicate_error).
        """
        clash = AccountFeeOverride.objects.for_account(self.account).filter(
            channel=cleaned["channel"], category_code=cleaned.get("category_code", ""),
        )
        if self.instance.pk:
            clash = clash.exclude(pk=self.instance.pk)
        return clash.exists()
