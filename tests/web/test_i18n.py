"""Arabic translation completeness and bidi checks.

The goal: every page in /ar/ shows Arabic text, every amount or percentage sits
inside `<bdi>` or `.money` for correct mixed-direction rendering, the .po file
has no holes, and the default language (LANGUAGE_CODE) is Arabic.
"""

import re
from pathlib import Path

import pytest
from django.conf import settings
from django.test import Client
from django.utils import translation

from tests.factories import (
    DEFAULT_PASSWORD,
    make_account,
    make_cost,
    make_listing,
    make_product,
    make_schedule,
    make_user,
)

PO_PATH = Path(settings.BASE_DIR) / "locale" / "ar" / "LC_MESSAGES" / "django.po"

# ---------------------------------------------------------------------------
# 1. .po completeness: every entry has a translation, nothing is fuzzy
# ---------------------------------------------------------------------------


def test_po_has_no_untranslated_or_fuzzy_entries():
    """Every non-header msgid in the .po file has a non-empty msgstr and no fuzzy flag."""
    text = PO_PATH.read_text(encoding="utf-8")
    blocks = re.split(r"\n{2,}", text)

    for block in blocks:
        lines = block.strip().splitlines()
        if not lines:
            continue

        # Skip pure-comment blocks and the header (empty msgid "")
        has_msgid = False
        is_header = False
        is_fuzzy = False
        for line in lines:
            if line.startswith("#, ") and "fuzzy" in line:
                is_fuzzy = True
            if line.startswith('msgid "'):
                has_msgid = True
                if line == 'msgid ""':
                    # Could be the header or a multi-line msgid
                    next_lines = [ln for ln in lines if not ln.startswith("#")]
                    if len(next_lines) >= 2 and next_lines[1].startswith('msgstr "'):
                        is_header = True

        if not has_msgid or is_header:
            continue

        assert not is_fuzzy, f"Fuzzy entry found:\n{block}"

        # Collect all msgstr values (singular + plural forms)
        msgstr_values = []
        for line in lines:
            if re.match(r'msgstr(\[\d+\])? "', line):
                val = re.search(r'"(.*)"', line).group(1)
                msgstr_values.append(val)
            elif line.startswith('"') and msgstr_values:
                # Continuation line of a msgstr
                val = re.search(r'"(.*)"', line).group(1)
                msgstr_values[-1] += val

        assert any(v for v in msgstr_values), (
            f"Untranslated entry:\n{block}"
        )


# ---------------------------------------------------------------------------
# 2. Placeholders match between msgid and msgstr
# ---------------------------------------------------------------------------

PYTHON_PLACEHOLDER = re.compile(r"%\(\w+\)[sd]")
TEMPLATE_VAR = re.compile(r"\{\{[^}]+\}\}")


def _extract_placeholders(text):
    """Return the sorted list of %(name)s and {{ var }} placeholders."""
    return sorted(PYTHON_PLACEHOLDER.findall(text) + TEMPLATE_VAR.findall(text))


def test_po_placeholders_match():
    """%(name)s and {{ var }} sets are identical between msgid and msgstr."""
    text = PO_PATH.read_text(encoding="utf-8")
    blocks = re.split(r"\n{2,}", text)

    for block in blocks:
        lines = block.strip().splitlines()
        if not lines:
            continue

        # Gather msgid, msgid_plural, msgstr, msgstr[N]
        fields = {}
        current_field = None
        for line in lines:
            if line.startswith("#"):
                continue
            for prefix in ("msgid_plural ", "msgid ", "msgstr "):
                if line.startswith(prefix):
                    current_field = prefix.strip()
                    fields[current_field] = _unquote(line[len(prefix):])
                    break
            else:
                m = re.match(r"msgstr\[(\d+)\] ", line)
                if m:
                    current_field = f"msgstr[{m.group(1)}]"
                    fields[current_field] = _unquote(line[len(current_field) + 1:])
                elif line.startswith('"') and current_field:
                    fields[current_field] += _unquote(line)

        msgid = fields.get("msgid", "")
        if not msgid:
            continue  # header

        # For singular: compare msgid vs msgstr
        # For plural: compare msgid vs msgstr[0], and msgid_plural vs msgstr[0]
        # (all plural forms must have the same placeholder set as the msgid/msgid_plural)
        if "msgid_plural" in fields:
            id_phs = _extract_placeholders(msgid)
            plural_phs = _extract_placeholders(fields.get("msgid_plural", ""))
            # All msgstr[N] must have the same placeholders as the corresponding msgid
            # (singular or plural, they share the same set in Django's ngettext)
            expected = sorted(set(id_phs + plural_phs))
            for key, val in fields.items():
                if key.startswith("msgstr["):
                    actual = _extract_placeholders(val)
                    assert actual == expected, (
                        f"Placeholder mismatch in {key}:\n"
                        f"  expected {expected}\n"
                        f"  got      {actual}\n"
                        f"  block:\n{block}"
                    )
        else:
            msgstr = fields.get("msgstr", "")
            id_phs = _extract_placeholders(msgid)
            str_phs = _extract_placeholders(msgstr)
            assert id_phs == str_phs, (
                f"Placeholder mismatch:\n"
                f"  msgid  placeholders: {id_phs}\n"
                f"  msgstr placeholders: {str_phs}\n"
                f"  block:\n{block}"
            )


def _unquote(s):
    s = s.strip()
    if s.startswith('"') and s.endswith('"'):
        s = s[1:-1]
    return s.replace("\\n", "\n").replace("\\t", "\t").replace('\\"', '"')


# ---------------------------------------------------------------------------
# 3. Root URL redirects to Arabic by default
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_root_redirects_to_arabic_by_default():
    """With no Accept-Language header the root URL redirects to /ar/ (LANGUAGE_CODE).

    The redirect is handled by i18n_patterns / LocaleMiddleware at the HTTP level.
    When no cookie, no header and no URL prefix give a language, it falls back to
    settings.LANGUAGE_CODE, which is now "ar".  We enter an Arabic override to simulate
    the production state (the autouse fixture activates English for other tests).
    """
    assert settings.LANGUAGE_CODE == "ar"
    with translation.override("ar"):
        response = Client().get("/", follow=False)
    assert response.status_code == 302
    assert response.url == "/ar/"


# ---------------------------------------------------------------------------
# 4. English browser gets English
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_english_browser_gets_english():
    """Accept-Language: en redirects to /en/ even when LANGUAGE_CODE is Arabic."""
    with translation.override("ar"):
        response = Client(HTTP_ACCEPT_LANGUAGE="en").get("/", follow=False)
    assert response.status_code == 302
    assert response.url == "/en/"


# ---------------------------------------------------------------------------
# 5. Arabic pages have no stray English UI words
# ---------------------------------------------------------------------------

# Technical terms and brands that are EXPECTED in Latin on Arabic pages.
LATIN_ALLOWLIST = {
    # Brand names and product identifiers
    "Hamish", "Amazon", "noon", "Salla", "Shopify", "ZATCA",
    # Technical / financial abbreviations (some < 4 chars, but just in case)
    "SAR", "VAT", "SKU", "ASIN", "FBA", "FBN", "FBP",
    "USB", "SSD", "USD", "CNY", "AED", "EUR", "GBP", "TRY",
    # HTML / CSS artefacts that might survive tag stripping
    "nbsp", "html", "lang", "true", "false", "rtl", "ltr", "bdi",
    # Django / HTMX residue in attributes
    "htmx", "csrf", "hx",
    # misc technical
    "CSRF",
    # Language-switcher label (the English button says "English" on Arabic pages)
    "English",
}
LATIN_ALLOWLIST_LOWER = {w.lower() for w in LATIN_ALLOWLIST}


def _strip_to_visible_text(html):
    """Remove HTML tags, then digits and common punctuation.

    Also extracts text from aria-label, placeholder, title and alt
    attributes so untranslated accessibility strings are caught.
    """
    # Pull out accessibility-relevant attribute values before stripping tags.
    attr_texts = re.findall(
        r'(?:aria-label|placeholder|title|alt)="([^"]*)"', html,
    )
    text = re.sub(r"<[^>]+>", " ", html)             # strip all tags
    text += " " + " ".join(attr_texts)                # append attribute text
    text = re.sub(r"&\w+;", " ", text)                # strip HTML entities
    text = re.sub(r"[0-9%.,:;!?/·()@#\-+=\"'×÷]+", " ", text)
    return text


def _latin_words(text):
    """Return the set of Latin-only words of 4+ characters."""
    return {w for w in re.findall(r"[A-Za-z]{4,}", text)}


def _check_stray(html, label, collector):
    """Extract visible + attribute text, find stray Latin words, add to collector."""
    text = _strip_to_visible_text(html)
    words = _latin_words(text)
    stray = {w for w in words if w.lower() not in LATIN_ALLOWLIST_LOWER}
    # Ignore user-supplied English product names that naturally appear on some pages,
    # and the test seller's email (…@example.test) in the sidebar's account card.
    stray -= {"Test", "Widget", "Kettle", "Lamp", "example", "test"}
    if stray:
        collector[label] = sorted(stray)


@pytest.mark.django_db
def test_arabic_pages_have_no_english_ui_words(settings):
    """Every Arabic page — authenticated, anonymous, POST result, 404 — shows Arabic UI."""
    user = make_user("ar-test@example.com")
    account = make_account("متجر اختبار", user=user)
    make_schedule("amazon_sa")
    product = make_product(account, sku="TST-1", name_en="Test Widget",
                           name_ar="ودجة اختبار")
    make_cost(product, purchase="40")
    listing = make_listing(product, "amazon_sa", price="99")

    # --- Authenticated pages ---
    auth_client = Client()
    auth_client.login(email="ar-test@example.com", password=DEFAULT_PASSWORD)

    auth_urls = [
        "/ar/",
        "/ar/calculator/",
        "/ar/dashboard/",
        "/ar/market/",
        f"/ar/products/{product.pk}/",
        f"/ar/products/{product.pk}/edit/",
        # Form pages: labels, placeholders, help text are prime leak spots.
        f"/ar/products/{product.pk}/costs/new/",
        f"/ar/products/{product.pk}/listings/new/",
        f"/ar/listings/{listing.pk}/edit/",
        "/ar/settings/overrides/new/?channel=amazon_sa",
        "/ar/settings/",
    ]

    all_stray = {}
    for url in auth_urls:
        response = auth_client.get(url)
        assert response.status_code == 200, f"{url} returned {response.status_code}"
        _check_stray(response.content.decode(), url, all_stray)

    # --- Anonymous pages ---
    anon_client = Client()

    # Anonymous landing page (the public home / hero).
    resp = anon_client.get("/ar/")
    assert resp.status_code == 200
    _check_stray(resp.content.decode(), "/ar/ (anon)", all_stray)

    # Calculator POST result (non-HTMX: full page with the profit breakdown).
    calc_data = {
        "purchase": "40", "currency": "SAR", "fx_rate": "",
        "inbound_shipping": "5", "customs": "3", "packaging": "2",
        "channel": "amazon_sa", "category_channel": "amazon_sa",
        "category": "", "fulfilment": "self", "fulfilment_fee": "",
        "price": "99", "vat_registered": "on",
        "own_shipping": "", "ad_cost_per_unit": "",
        "return_rate_pct": "", "cost_per_return": "", "target_margin": "",
    }
    resp = anon_client.post("/ar/calculator/", calc_data)
    assert resp.status_code == 200
    _check_stray(resp.content.decode(), "/ar/calculator/ (POST)", all_stray)

    # 404 error page (needs DEBUG off for the custom template).
    settings.DEBUG = False
    resp = anon_client.get("/ar/no-such-page/")
    assert resp.status_code == 404
    _check_stray(resp.content.decode(), "/ar/no-such-page/ (404)", all_stray)

    assert not all_stray, (
        "Untranslated English words found on Arabic pages:\n"
        + "\n".join(f"  {url}: {words}" for url, words in all_stray.items())
    )


# ---------------------------------------------------------------------------
# 6. Amounts and percentages are wrapped for mixed-direction rendering
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_mixed_direction_amounts_wrapped():
    """In Arabic, every amount/percentage in the waterfall, stats, dashboard and
    calculator result sits inside a .money span or a <bdi> tag."""
    user = make_user("bidi-test@example.com")
    account = make_account("متجر RTL", user=user)
    make_schedule("amazon_sa")
    product = make_product(account, sku="BIDI-1", name_en="Lamp",
                           name_ar="مصباح")
    make_cost(product, purchase="30")
    make_listing(product, "amazon_sa", price="99")

    client = Client()
    client.login(email="bidi-test@example.com", password=DEFAULT_PASSWORD)

    # Product detail page contains the waterfall breakdown and profit stats.
    response = client.get(f"/ar/products/{product.pk}/")
    assert response.status_code == 200
    html = response.content.decode()

    # Dashboard has amounts and percentages.
    dash = client.get("/ar/dashboard/")
    assert dash.status_code == 200
    html += dash.content.decode()

    # Calculator result page (anonymous POST with a full profit breakdown).
    calc_data = {
        "purchase": "30", "currency": "SAR", "fx_rate": "",
        "inbound_shipping": "", "customs": "", "packaging": "",
        "channel": "amazon_sa", "category_channel": "amazon_sa",
        "category": "", "fulfilment": "self", "fulfilment_fee": "",
        "price": "99", "vat_registered": "on",
        "own_shipping": "", "ad_cost_per_unit": "",
        "return_rate_pct": "", "cost_per_return": "", "target_margin": "",
    }
    calc_resp = Client().post("/ar/calculator/", calc_data)
    assert calc_resp.status_code == 200
    html += calc_resp.content.decode()

    # Find amount-like patterns between HTML tags (>NUMBER<) and check
    # each one is inside a <bdi> or class="money" wrapper.
    #
    # What counts as an amount:
    #   - decimal numbers:        12.34, -1,234.56
    #   - percentages (int/dec):  15%, 10.73%
    #   - currency-suffixed:      99 SAR, 12.34 ر.س
    amount_pattern = re.compile(
        r'(?P<prefix>[^>]{0,200})>'
        r'(?P<num>'
        r'-?\d[\d,]*\.\d+%?'                       # decimal (optionally %)
        r'|-?\d[\d,]*%'                             # integer percentage
        r'|-?\d[\d,]*(?:\.\d+)?\s*(?:SAR|ر\.س)'    # currency-suffixed
        r')'
        r'<(?P<suffix>[^>]*>)',
        re.DOTALL,
    )

    unwrapped = []
    for m in amount_pattern.finditer(html):
        num = m.group("num")
        prefix = m.group("prefix")
        # Inside a <bdi> or <span class="money"> → correctly wrapped.
        if 'class="money"' in prefix or "<bdi" in prefix:
            continue
        if 'class="money"' in m.group(0):
            continue
        # Inside an attribute value (e.g. data-value="12.34") → not visible.
        if '="' in prefix[-20:]:
            continue
        unwrapped.append(num)

    assert not unwrapped, (
        f"Found {len(unwrapped)} unwrapped amounts on Arabic pages: "
        f"{unwrapped[:10]}"
    )


def test_po_file_has_no_duplicate_entries():
    """Linux msgfmt (compilemessages in the Docker build) refuses a .po file with the same
    msgid twice, which fails the deploy; the Windows helper script does not notice."""
    import re
    from collections import Counter
    from pathlib import Path

    po = Path(__file__).resolve().parents[2] / "locale" / "ar" / "LC_MESSAGES" / "django.po"
    text = po.read_text(encoding="utf-8")
    # One key per entry: optional msgctxt + msgid (the header's empty msgid is skipped).
    keys = re.findall(r'^(?:msgctxt "(.*)"\n)?msgid "(.+)"$', text, flags=re.MULTILINE)
    duplicates = [key for key, count in Counter(keys).items() if count > 1]
    assert not duplicates, f"Duplicate entries in django.po: {duplicates}"
