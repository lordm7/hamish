# Hamish Plan 1: Foundation & Profit Core Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A working multi-seller Django app where a seller signs up, adds products with full costs and per-channel
listings, and sees a true-profit breakdown, a dashboard, and a target-price calculator. It also includes a free public
calculator and demo data.

**Architecture:** One Django project (`config/`) with focused apps: `pricing` (a pure-Python profit engine with no Django
imports), `accounts` (users, seller accounts, tenant scoping), `catalog` (channels, fee schedules, products, costs,
listings), and `web` (layout, pages, HTMX views). Every account-owned query goes through `for_account()`. Server-rendered
templates use HTMX for partial updates and Tailwind for styling.

**Tech Stack:** Python 3.13 (via uv), Django 5.2 LTS, PostgreSQL 17 (Docker Compose), django-allauth, django-environ,
HTMX 2, Tailwind CSS v4 standalone CLI, pytest + pytest-django, ruff, GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-11-21-profit-core-design.md`

**Revised 2026-11-21 for design v2.** This plan covers weeks 1–7.
**Plan 2 (weeks 8–12, written after this plan is approved):** read-only Salla connection (OAuth, product sync, order
aggregates, webhooks, token encryption, host allowlist, no-PII test), the actual fee source, PDPL features (privacy page,
export, deletion, breach procedure, record of processing), full Arabic translation and RTL polish, production
Dockerfile and deployment. **Stretch:** CSV/Excel import, AI invoice reading. This plan marks every UI string for
translation and renders `dir="rtl"`, so Plan 2 only fills the translations.

## Global Constraints
- Saudi market: currency SAR, **VAT 15%** (`Decimal("0.15")`), Arabic + English UI, RTL for Arabic.
- Money is always `Decimal`, rounded to halalas (`Decimal("0.01")`, `ROUND_HALF_UP`) per line item. Never use `float`.
- The engine always works in SAR; foreign-currency costs are converted with the seller-entered rate frozen on the cost record.
- Profit scope is **per unit sold**: ads (per unit) and returns (rate × cost per return) are included; no monthly overheads.
- Every result states its fee source: `actual` ("actual (from store)"), `table` ("fee table (verified on …)"), `seller` ("entered by seller"). Resolution per component: actual → seller → table → unknown (warning, never a silent 0).
- Invariants (design §8): (a) tenant isolation with an unscoped-query guard; (b) no pooling: no calculation or aggregate shown to one seller uses another seller's non-public data; (c) official sources only.
- Every fee value carries `source_url` and `verified_on`. **Never invent fee numbers**; unknown values stay empty and are flagged.
- Every profit result is labelled an **estimate** and shows the fee schedule's `verified_on` date.
- All account-owned data is read through `Model.objects.for_account(account)`; views never call bare `.objects` on account-owned models.
- Free tiers only; all config via environment variables (`DATABASE_URL`, `SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS`).
- Code must be plain, conventional and commented at module level: the user (Java background, learning Python) must be able to explain it.
- UI quality bar: "everything perfect". Use the `frontend-design` skill for Task 7 and keep its design tokens for every later template.
- Do not edit `.gitignore` to add `.cc-sessions/` or `CLAUDE-Archive.md` without asking the user (Task 1 asks).

## Review Focus
1. **Zero or blank numbers:** price 0, all costs 0 → no `ZeroDivisionError`; margin/ROI are `None` and render "—". (Task 2)
2. **Unreachable target:** target margin ≥ 100%, or fees that grow faster than revenue → `target_price` returns `None` and the UI says "not reachable" instead of hanging or returning nonsense. (Task 3, Task 9)
3. **Another seller's IDs in URLs:** product/listing/cost IDs belonging to another account → 404 on every view and HTMX endpoint, never 403 or a leak. (Task 4, Task 8)
4. **Arabic-Indic digits and separators** in money inputs (`٩٩٫٥`, `1,234.50`) → accepted and normalised to `99.5` / `1234.50`; garbage → field error. (Task 8)
5. **No fee schedule** for a channel+category, or a band that doesn't fit the product → breakdown shows a "fees missing" warning and the method used; it never silently treats unknown fees as 0 without saying so. (Task 2, Task 5)

---

## File Structure
```
pyproject.toml              deps, ruff, pytest config
docker-compose.yml          postgres for dev
.env.example                env vars
.github/workflows/ci.yml    lint + tests + makemigrations --check
manage.py
config/settings.py urls.py wsgi.py
pricing/engine.py           pure engine: dataclasses, breakdown(), target_price()
pricing/money.py            q() rounding + parse_money() (Arabic digits)
accounts/models.py          Account, Membership; AccountScopedQuerySet
accounts/middleware.py      request.account
accounts/mixins.py          AccountRequiredMixin
accounts/signals.py         create Account on signup
catalog/models.py           Channel, FeeSchedule, FulfilmentBand, AccountFeeOverride, Product, ProductCost, Listing
catalog/services.py         resolve_fees(), listing_breakdown(), to_engine_inputs()
catalog/fees/*.json         researched fee data with sources
catalog/migrations/         incl. data migrations for channels + fees
catalog/management/commands/seed_demo.py
web/views/*.py              landing, dashboard, products, listings, calculators, settings
web/forms.py
web/templates/...           base.html, partials/, pages
web/static/src/input.css    tailwind source; static/dist/app.css built
tests/...                   mirrors the apps
```

---

### Task 1: Project scaffold, dev database, CI

**Files:**
- Create: `pyproject.toml`, `manage.py`, `config/{__init__,settings,urls,wsgi}.py`, `docker-compose.yml`, `.env.example`, `.gitignore`, `.github/workflows/ci.yml`, `README.md`, `web/views/health.py`, `tests/conftest.py`, `tests/test_health.py`

**Interfaces:**
- Produces: `GET /healthz` → `200 "ok"`; settings read env via `django-environ`; `LANGUAGES = [("ar","العربية"),("en","English")]`, `LANGUAGE_CODE="en"`, `TIME_ZONE="Asia/Riyadh"`, `USE_I18N=True`, `LocaleMiddleware` enabled; i18n URL prefix via `i18n_patterns` for pages (not `/healthz`).

- [ ] **Step 1:** Install uv (`python -m pip install --user uv`), then `uv init --python 3.13` and add deps: `django>=5.2,<5.3 django-environ psycopg[binary] django-allauth django-htmx`, dev: `pytest pytest-django ruff`. Check each package's current version on PyPI; don't guess.
- [ ] **Step 2:** `docker-compose.yml`: service `db`, image `postgres:17`, port 5432, user/db/password `hamish`, named volume. `.env.example` with `DATABASE_URL=postgres://hamish:hamish@localhost:5432/hamish`, `SECRET_KEY`, `DEBUG=true`, `ALLOWED_HOSTS=localhost,127.0.0.1`.
- [ ] **Step 3: Write failing test** `tests/test_health.py::test_healthz_returns_ok`: `client.get("/healthz")` → status 200, body `b"ok"`.
- [ ] **Step 4:** Run `uv run pytest tests/test_health.py -v` → FAIL (404 / project missing).
- [ ] **Step 5:** Create the Django project in `config/`, the health view, and pytest config (`DJANGO_SETTINGS_MODULE=config.settings`).
- [ ] **Step 6:** `docker compose up -d db && uv run pytest -v` → PASS.
- [ ] **Step 7:** CI workflow: postgres service; `uv sync`, `uv run ruff check .`, `uv run python manage.py makemigrations --check --dry-run`, `uv run pytest`. `.gitignore`: python, `.env`, `.venv`, `staticfiles/`, `web/static/dist/`, `bin/tailwindcss*`. **Ask the user** whether to add `.cc-sessions/` and `CLAUDE-Archive.md` too.
- [ ] **Step 8:** Update the project `CLAUDE.md` "Stack & Key Commands" with the real install/run/test commands.
- [ ] **Step 9: Commit** `chore: scaffold django project, postgres, ci`.

---

### Task 2: Profit engine: `breakdown()`

**Files:**
- Create: `pricing/__init__.py`, `pricing/money.py`, `pricing/engine.py`, `tests/pricing/test_breakdown.py`, `tests/pricing/test_money.py`

**Interfaces (Produces):**
```python
# pricing/money.py
HALALA = Decimal("0.01"); VAT_RATE = Decimal("0.15")
def q(x: Decimal) -> Decimal            # quantize to HALALA, ROUND_HALF_UP
def parse_money(text: str) -> Decimal   # accepts Arabic-Indic digits ٠-٩, Arabic decimal sep '٫', thousands ',' or '٬'; raises ValueError

# pricing/engine.py  (no Django imports)
@dataclass(frozen=True) class CostInputs: purchase, inbound_shipping, customs, packaging, other: Decimal; vat_inclusive: bool
    # all in SAR. vat_inclusive=True means amounts include 15% recoverable input VAT.
@dataclass(frozen=True) class FulfilmentBand: max_weight_g: int; max_longest_cm: Decimal; fee: Decimal
@dataclass(frozen=True) class FeeRule: referral_pct: Decimal|None; min_referral_fee: Decimal; fixed_fee: Decimal;
    payment_pct: Decimal; bands: tuple[FulfilmentBand, ...]; verified_on: date|None; complete: bool
    # all fee amounts are ex-VAT; percentages as fractions (0.15). complete=False → some values unknown.
@dataclass(frozen=True) class ListingInputs: price: Decimal  # VAT-inclusive shelf price
    weight_g: int|None; longest_cm: Decimal|None; fulfilment_fee_override: Decimal|None; own_shipping: Decimal
    ad_cost_per_unit: Decimal = 0; return_rate_pct: Decimal = 0; cost_per_return: Decimal = 0
FeeSource = Literal["actual", "table", "seller", "unknown"]
# FeeRule gains: sources: dict[str, FeeSource]  # per component: "referral","fixed","payment","fulfilment"
@dataclass(frozen=True) class Breakdown: price, output_vat, net_revenue, referral_fee, fixed_fee, payment_fee,
    fulfilment_fee, fee_vat_cost, landed_cost, own_shipping, ad_cost, returns_cost, profit: Decimal;
    margin_pct: Decimal|None; roi_pct: Decimal|None; fulfilment_method: Literal["manual","band","none","missing"];
    fee_sources: dict[str, FeeSource]; warnings: tuple[str, ...]; verified_on: date|None
def breakdown(listing: ListingInputs, costs: CostInputs, fees: FeeRule, vat_registered: bool) -> Breakdown
```
**Rules (from the spec, exact):**
- referral = `max(q(price × referral_pct), min_referral_fee)`; payment = `q(price × payment_pct)`; both are computed on the VAT-inclusive price.
- fulfilment: override set → `"manual"`; else the first band (sorted by fee) where weight ≤ max_weight_g and longest ≤ max_longest_cm → `"band"`; bands exist but weight/size unknown or nothing fits → fee 0, `"missing"` + warning `"fulfilment_fee_missing"`; no bands → `"none"`.
- `referral_pct is None` or `complete=False` → warning `"fees_incomplete"`.
- VAT-registered: `output_vat = q(price − price/1.15)`, `net_revenue = price − output_vat`, `fee_vat_cost = 0`, landed = sum(costs) / 1.15 if `vat_inclusive` else sum(costs).
- Not registered: `output_vat = 0`, `net_revenue = price`, `fee_vat_cost = q(0.15 × (referral+fixed+payment+fulfilment))`, landed = sum(costs) as paid.
- ad_cost = ad_cost_per_unit (final cost, no VAT adjustment); returns_cost = `q(return_rate_pct/100 × cost_per_return)`; return_rate_pct must be 0–100 (else ValueError).
- profit = net_revenue − referral − fixed − payment − fulfilment − fee_vat_cost − landed − own_shipping − ad_cost − returns_cost.
- Any component whose source is `"unknown"` adds warning `"fees_incomplete"`.
- margin_pct = `q(profit / net_revenue × 100)` (None if net_revenue == 0); roi_pct = `q(profit / landed × 100)` (None if landed == 0).

- [ ] **Step 1: Write failing tests** (the spec's worked example: price 99, referral 15%, min 0, fixed 0, payment 0, manual fulfilment 12, costs 40/5/3/2/0 ex-VAT):
```python
def test_registered_worked_example():
    b = breakdown(L(price=D("99"), override=D("12")), C(40,5,3,2,0, vat_inclusive=False), F(referral_pct=D("0.15")), vat_registered=True)
    assert (b.output_vat, b.net_revenue, b.referral_fee, b.profit) == (D("12.91"), D("86.09"), D("14.85"), D("9.24"))
    assert (b.margin_pct, b.roi_pct, b.fulfilment_method) == (D("10.73"), D("18.48"), "manual")
def test_unregistered_worked_example():   # same inputs, vat_registered=False
    assert (b.fee_vat_cost, b.profit, b.margin_pct, b.roi_pct) == (D("4.03"), D("18.12"), D("18.30"), D("36.24"))
def test_vat_inclusive_costs_are_reduced_when_registered():   # costs 57.50 incl → landed 50.00
def test_min_referral_fee_applies():        # price 10, pct 0.15, min 5 → referral 5.00
def test_band_selected_by_weight_and_size(): # two bands; 300 g/20 cm picks cheaper fitting band → "band"
def test_missing_band_data_warns():          # bands present, weight None → fee 0, "missing", "fulfilment_fee_missing" in warnings
def test_incomplete_fee_rule_warns():        # referral_pct None → "fees_incomplete"
def test_zero_price_and_zero_costs_no_crash():  # margin_pct None, roi_pct None
def test_loss_is_negative_profit():          # price 20, costs 50 → profit < 0
def test_ads_and_returns_worked_example():  # ads 5, returns 8% × 25 → ad_cost 5.00, returns_cost 2.00, profit 2.24, margin 2.60
def test_ads_and_returns_unregistered():    # same, vat_registered=False → profit 11.12, margin 11.23
def test_zero_ads_returns_reproduce_v1():   # explicit zeros → 9.24 exactly
def test_return_rate_out_of_range_raises(): # 101 → ValueError
def test_fee_sources_passed_through():      # FeeRule.sources → Breakdown.fee_sources; "unknown" → "fees_incomplete"
# test_money.py
def test_parse_money_arabic_digits(): assert parse_money("٩٩٫٥") == D("99.5")
def test_parse_money_thousands(): assert parse_money("1,234.50") == D("1234.50")
def test_parse_money_rejects_garbage(): with pytest.raises(ValueError): parse_money("abc")
```
- [ ] **Step 2:** `uv run pytest tests/pricing -v` → FAIL (import error).
- [ ] **Step 3:** Implement `pricing/money.py` and `pricing/engine.py` per the interfaces and rules. Module docstring explains the VAT rules in plain English, with ZATCA as the source.
- [ ] **Step 4:** `uv run pytest tests/pricing -v` → PASS.
- [ ] **Step 5: Commit** `feat(pricing): profit breakdown engine with VAT rules`.

---

### Task 3: Profit engine: `target_price()`

**Files:** Modify `pricing/engine.py`; Create `tests/pricing/test_target_price.py`

**Interfaces (Produces):**
```python
@dataclass(frozen=True) class Target: kind: Literal["margin_pct","profit_sar"]; value: Decimal
def target_price(listing: ListingInputs, costs: CostInputs, fees: FeeRule, vat_registered: bool, target: Target) -> Decimal | None
# smallest price (to the halala) whose breakdown meets the target; listing.price is ignored. None if unreachable.
```
**Algorithm (not determined by the signature):** profit is non-decreasing in price, but piecewise because of the minimum
fee and rounding. Bisect over integer halalas in `[0, 10_000_000]` (100,000 SAR) for the smallest price whose
`breakdown()` meets the target (`margin_pct ≥ value` or `profit ≥ value`). If the upper bound doesn't meet it → `None`.
`margin_pct` target ≥ 100 → `None` immediately.

- [ ] **Step 1: Write failing tests:**
```python
def test_target_margin_20_worked_example(): assert target_price(..., Target("margin_pct", D("20"))) == D("113.62")
def test_one_halala_less_misses_target():   # breakdown at 113.61 has margin_pct < 20
def test_target_profit_sar_roundtrip():     # target 25 SAR → breakdown(price).profit >= 25 and at price-0.01 < 25
def test_unreachable_margin_returns_none(): # Target("margin_pct", D("100")) → None
def test_unreachable_when_fees_exceed_revenue(): # referral_pct 0.95 registered → None
def test_target_with_ads_and_returns():     # ads 5, returns 8% × 25, Target margin 20 → D("126.45")
```
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run `uv run pytest tests/pricing -v` → PASS.
- [ ] **Step 5: Commit** `feat(pricing): target price solver`.

---

### Task 4: Accounts, signup, tenant scoping

**Files:**
- Create: `accounts/{models,middleware,mixins,signals,apps,admin}.py`, `tests/accounts/test_signup.py`, `tests/accounts/test_scoping.py`, `tests/factories.py`
- Modify: `config/settings.py` (allauth: email-only login, `ACCOUNT_LOGIN_METHODS={"email"}`, `ACCOUNT_SIGNUP_FIELDS=["email*","password1*","password2*"]`, email verification `"optional"` in dev via env, console email backend in dev; `LOGIN_REDIRECT_URL="dashboard"`).

**Interfaces (Produces):**
```python
class Account(models.Model): name: CharField(120); vat_registered: BooleanField(default=False)
    target_margin_pct: DecimalField(5,2, default=20); thin_margin_pct: DecimalField(5,2, default=10); created_at
class Membership(models.Model): user: OneToOne(User); account: FK(Account, related_name="memberships"); role: CharField(default="owner")
class UnscopedQueryError(RuntimeError)
class AccountScopedQuerySet(models.QuerySet):
    def for_account(self, account: Account) -> "AccountScopedQuerySet"   # filter(account=account), marks queryset scoped
    def unscoped(self) -> "AccountScopedQuerySet"                         # admin + management commands only
    # evaluating (iter/len/get/count/exists/aggregate/update/delete) a queryset that is neither scoped nor unscoped
    # raises UnscopedQueryError. Related managers reached from a scoped parent object (product.costs) count as scoped.
class AccountOwned(models.Model):  # abstract; account FK + objects = AccountScopedQuerySet.as_manager()
# middleware: request.account = user's Account or None
class AccountRequiredMixin(LoginRequiredMixin)  # also 404s if request.account is None
def get_owned_or_404(model, account, **lookup)  # model.objects.for_account(account) then get_object_or_404
```
- [ ] **Step 1: Write failing tests:** `test_unscoped_evaluation_raises` (bare `.objects.all()` on an AccountOwned test model → UnscopedQueryError); `test_views_never_call_unscoped` (scan `web/` source for `.unscoped(` → none); `test_signup_creates_account_and_membership` (post to allauth signup → one Account named after the email local part, Membership role owner); `test_middleware_sets_request_account`; `test_for_account_filters_other_accounts` (use a tiny test-only model, or wait for Product in Task 5 and keep this assertion on Membership-linked data); `test_anonymous_redirected_to_login` for a mixin-protected dummy view.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run `uv run pytest tests/accounts -v` → PASS.
- [ ] **Step 5: Commit** `feat(accounts): seller accounts, signup, tenant scoping`.

---

### Task 5: Catalog models, fee resolution, engine adapter

**Files:**
- Create: `catalog/{models,services,admin,apps}.py`, `catalog/migrations/0002_seed_channels.py`, `tests/catalog/test_models.py`, `tests/catalog/test_services.py`

**Interfaces (Produces):**
```python
class Channel: code: SlugField(unique)  # amazon_sa, noon, salla, zid, shopify, physical, other
    name_en, name_ar; kind: choices("marketplace","own_store","physical")
class FeeSchedule: channel FK; category_code: SlugField (blank = channel default); category_name_en/ar
    referral_pct: Decimal(6,4) null; min_referral_fee, fixed_fee: Decimal(10,2) default 0; payment_pct: Decimal(6,4) default 0
    fulfilment_method: CharField  # e.g. "fba", "noon_fulfilment", "self" (blank = any)
    effective_from: date; source_url: URLField; verified_on: date; notes; complete: Boolean
class FulfilmentBand: schedule FK(related_name="bands"); max_weight_g: int; max_longest_cm: Decimal(6,1); fee: Decimal(10,2)
class AccountFeeOverride(AccountOwned): channel FK; category_code; referral_pct/payment_pct/fixed_fee nullable
class Product(AccountOwned): name_en, name_ar (one required), sku, barcode, brand, model_number, category_code,
    weight_g null, longest_cm null, asin, noon_sku, created_at; unique (account, sku) when sku non-blank
    ad_cost_per_unit, cost_per_return: Decimal(10,2) default 0; return_rate_pct: Decimal(5,2) default 0 (0–100)
    source: choices("manual","salla") default "manual"; external_id: CharField(blank)   # filled by Plan 2 sync
class ActualFeeSummary(AccountOwned): product FK; channel FK; period_start, period_end: date; units: int
    referral_per_unit, fixed_per_unit, payment_per_unit, fulfilment_per_unit: Decimal(10,2) null   # null = no actual
    # model + resolution only in this plan; populated by Plan 2 (Salla COD fees) and Project 2 (SP-API Finances)
class ProductCost(AccountOwned): product FK(related_name="costs"); purchase, inbound_shipping, customs, packaging, other: Decimal(12,2)
    currency: CharField(3, default "SAR"); fx_rate_to_sar: Decimal(12,6, default 1); vat_inclusive: bool; effective_from: date
    # Product.current_cost -> latest by effective_from
class Listing(AccountOwned): product FK(related_name="listings"); channel FK; price: Decimal(12,2); fulfilment_method;
    category_code; fulfilment_fee_override: Decimal null; own_shipping: Decimal default 0; unique(product, channel)

# catalog/services.py
def resolve_fees(account, channel, category_code, fulfilment_method, on: date) -> tuple[FeeRule, FeeSchedule | None]
    # latest schedule with effective_from <= on, matching (category_code, fulfilment_method) falling back to channel default
    # (blank category); then the account override replaces non-null fields. No schedule → FeeRule(referral_pct=None, ..., complete=False)
    # Final per-component precedence: latest ActualFeeSummary for (product, channel) → "actual"; account override or
    # listing manual fee → "seller"; schedule value → "table"; else "unknown". Sets FeeRule.sources accordingly.
    # (signature gains product: Product | None = None; the public calculator passes None)
def to_cost_inputs(cost: ProductCost | None) -> CostInputs    # converts each field × fx_rate_to_sar; None → zero costs
def listing_breakdown(listing: Listing, on: date | None = None) -> Breakdown
def listing_target_price(listing: Listing, target: Target) -> Decimal | None
```
- [ ] **Step 1: Write failing tests:** `test_seeded_channels_exist` (7 codes); `test_resolve_prefers_category_then_default`; `test_resolve_picks_latest_effective_schedule`; `test_account_override_replaces_fields`; `test_no_schedule_gives_incomplete_rule` (Review Focus 5); `test_fx_conversion_usd_cost` (purchase 10 USD × 3.75 → 37.50 SAR); `test_listing_breakdown_matches_engine_worked_example` (DB-built version of Task 2 example → profit 9.24); `test_product_for_account_isolation` (two accounts, `Product.objects.for_account(a)` excludes b's); `test_fee_source_precedence` (actual beats override beats table; missing → "unknown"); `test_actual_fees_never_cross_accounts` (account B's ActualFeeSummary for a same-SKU product never affects A's breakdown, invariant b).
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement models, admin (FeeSchedule with inline bands, list filters by channel), the seed-channels data migration, and services. **Step 4:** `uv run pytest -v` → PASS.
- [ ] **Step 5: Commit** `feat(catalog): products, costs, listings, fee schedules`.

---

### Task 6: Real fee data with sources

**Files:** Create `catalog/fees/{amazon_sa,noon,salla,zid,shopify}.json`, `catalog/fees/SOURCES.md`, `catalog/management/commands/load_fees.py`, `tests/catalog/test_fee_data.py`

**Interfaces:** JSON = list of schedules matching `FeeSchedule` fields + `bands: [...]`. `manage.py load_fees` upserts by (channel, category_code, fulfilment_method, effective_from). It runs as part of setup and is idempotent.

- [ ] **Step 1: Write failing tests:** `test_every_fee_entry_has_source_and_date` (loads all JSON: `source_url` starts with `https://`, `verified_on` is an ISO date); `test_percentages_are_fractions` (0 ≤ pct < 1); `test_load_fees_is_idempotent` (run twice → same row count).
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Research **official** fee pages (Amazon.sa seller fees, Noon seller fees, Salla/Zid/Shopify payment fees) with WebSearch/web-fetch. Enter only what the source states; set `complete=false` and explain in `notes` where values are unknown. Record each URL and today's date in `SOURCES.md`. Physical shop: one schedule, all zero, `complete=true`, source = "n/a: seller-entered".
- [ ] **Step 4:** Implement `load_fees`; `uv run pytest tests/catalog -v` → PASS.
- [ ] **Step 5: Commit** `feat(catalog): researched fee schedules with sources`.

---

### Task 7: Design system, base layout, landing page, language switch

**Files:** Create `web/templates/base.html`, `web/templates/partials/{nav,messages,estimate_note}.html`, `web/templates/landing.html`, allauth template overrides (`templates/account/{login,signup}.html`), `web/static/src/input.css`, `bin/` Tailwind download script `scripts/get_tailwind.py`, `web/views/pages.py`, `tests/web/test_layout.py`

**Interfaces (Produces):** `base.html` blocks `title`, `content`; `<html lang="{{ LANGUAGE_CODE }}" dir="{% if LANGUAGE_BIDI %}rtl{% else %}ltr{% endif %}">`; HTMX loaded from a vendored file `web/static/vendor/htmx.min.js` (pinned version); CSRF header set for HTMX via `hx-headers` on `<body>`; the `estimate_note` partial takes `verified_on` and renders "Estimate · fees verified on {date}"; language switch posts to `set_language`. Fonts: an Arabic-capable family (e.g. IBM Plex Sans Arabic + IBM Plex Sans via Google Fonts). Use Tailwind logical properties (`ms-`, `me-`, `ps-`, `pe-`) everywhere so RTL works without overrides.

- [ ] **Step 1:** Invoke the `frontend-design` skill. Produce the visual direction (palette tokens as CSS variables, type scale, spacing, components: button, input, card, table, badge for loss/thin/ok, waterfall row) in `input.css`. Show the user a screenshot of the landing + login pages before moving on.
- [ ] **Step 2: Write failing tests:** `test_landing_renders` (GET `/en/` 200, contains "Hamish"); `test_arabic_sets_rtl` (GET `/ar/` contains `dir="rtl"` and `lang="ar"`); `test_login_page_uses_base_layout`.
- [ ] **Step 3:** Run → FAIL. **Step 4:** Implement. **Step 5:** `uv run pytest tests/web -v` → PASS; build CSS (`bin/tailwindcss -i web/static/src/input.css -o web/static/dist/app.css --minify`) and check in a browser at both languages.
- [ ] **Step 6: Commit** `feat(web): design system, layout, landing, language switch`.

---

### Task 8: Products, costs and listings (CRUD with HTMX)

**Files:** Create `web/forms.py`, `web/views/products.py`, templates `products/{list,form,detail}.html`, `partials/{cost_form,listing_row,listing_form}.html`, `tests/web/test_products.py`, `tests/web/test_isolation.py`

**Interfaces (Produces):**
```python
class MoneyField(forms.DecimalField)  # to_python uses pricing.money.parse_money; error "Enter an amount like 99.50"
class ProductForm(ModelForm), ProductCostForm(ModelForm)  # clean(): currency != "SAR" requires fx_rate_to_sar > 0
class ListingForm(ModelForm)  # channel choices exclude channels the product already has
# URLs (inside i18n_patterns, all AccountRequiredMixin):
products/ (list) · products/new/ · products/<int:pk>/ (detail) · products/<int:pk>/edit/ · products/<int:pk>/delete/
products/<int:pk>/costs/new/ (HTMX) · products/<int:pk>/listings/new/ (HTMX) · listings/<int:pk>/edit/ · listings/<int:pk>/delete/
```
All lookups use `get_owned_or_404(..., account=request.account, pk=pk)`.

- [ ] **Step 1: Write failing tests:** `test_create_product_with_cost_and_listing`; `test_money_field_accepts_arabic_digits` (cost purchase "٤٠" → 40.00); `test_money_field_accepts_thousands` ("1,234.50"); `test_foreign_currency_requires_rate`; `test_duplicate_channel_listing_rejected`; `test_isolation_404s` (parametrized over every URL above with another account's pk → 404 for GET and POST); `test_cost_history_kept` (second cost → product.current_cost is the newer one, old row still exists).
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement (HTMX swaps for cost/listing forms; full-page fallbacks work without JS). **Step 4:** `uv run pytest -v` → PASS.
- [ ] **Step 5: Commit** `feat(web): product, cost and listing management`.

---

### Task 9: Product detail: breakdown cards + inline target price

**Files:** Modify `web/views/products.py`; Create `partials/breakdown_card.html`, `partials/target_result.html`, `web/views/calculators.py` (`target_for_listing`), `tests/web/test_breakdown_view.py`

**Interfaces:** `GET products/<pk>/` renders one card per listing using `listing_breakdown()`: waterfall rows price → VAT → each fee (with its source label) → landed cost → own shipping → **ads** → **returns** → profit, margin %, ROI %, fulfilment method label, warnings as badges, `estimate_note` with `verified_on`. `POST listings/<pk>/target/` (HTMX, fields `kind`, `value`) → `target_result.html` showing the price or "Not reachable with these fees and costs".

- [ ] **Step 1: Write failing tests:** `test_detail_shows_worked_example_numbers` (contains "9.24" and "10.73"); `test_ads_and_returns_lines_shown` (2.24 and separate "Ads" / "Returns" rows); `test_fee_source_labels_shown` ("fee table (verified on …)", "entered by seller"); `test_detail_shows_estimate_and_verified_date`; `test_fees_missing_warning_rendered` (listing on channel with no schedule); `test_target_endpoint_returns_113_62`; `test_target_unreachable_message`; `test_target_endpoint_isolation_404`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS; check visually in both languages.
- [ ] **Step 5: Commit** `feat(web): profit breakdown cards and target price`.

---

### Task 10: Dashboard

**Files:** Create `web/views/dashboard.py`, `templates/dashboard.html`, `partials/dashboard_table.html`, `catalog/services.py::dashboard_rows`, `tests/web/test_dashboard.py`

**Interfaces:**
```python
@dataclass class DashboardRow: listing: Listing; breakdown: Breakdown; status: Literal["loss","thin","ok","unknown"]
def dashboard_rows(account, channel_code: str | None = None, status: str | None = None, sort: str = "margin") -> list[DashboardRow]
# status: profit < 0 → loss; margin_pct < account.thin_margin_pct → thin; margin_pct None → unknown; else ok
def dashboard_summary(rows) -> dict  # products count, listings count, loss count, thin count, average margin (of non-None)
```
`GET /dashboard/`: summary tiles, a table sorted by margin ascending (worst first), channel + status filters via HTMX (`hx-get` swaps the table, URL pushed). Empty state links to "Add your first product".

- [ ] **Step 1: Write failing tests:** `test_status_classification` (loss/thin/ok/unknown); `test_sorted_worst_first`; `test_filter_by_channel_and_status`; `test_summary_counts_and_average`; `test_dashboard_only_shows_own_account`; `test_empty_state`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS. **Step 5: Commit** `feat(web): seller dashboard`.

---

### Task 11: Public beginner calculator (no login)

**Files:** Create `web/views/calculators.py::public_calculator`, `templates/calculator.html`, `partials/calc_result.html`, `web/forms.py::PublicCalculatorForm`, `tests/web/test_public_calculator.py`

**Interfaces:** `GET/POST /calculator/` (public). Fields: purchase, currency + fx rate, inbound_shipping, customs, packaging, channel, category (from FeeSchedules of the channel), fulfilment fee (optional manual), price, vat_registered, optional target margin. Uses `resolve_fees(account=None, ...)` and the engine directly; saves nothing. HTMX updates the result as the user types (`hx-trigger="input changed delay:400ms"`). CTA: "Create a free account to track all your products". The landing page links here.

- [ ] **Step 1: Write failing tests:** `test_calculator_anonymous_ok`; `test_calculator_worked_example` (shows 9.24); `test_calculator_with_target_shows_price`; `test_calculator_invalid_input_shows_field_errors` (no 500); `test_calculator_creates_no_rows`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS. **Step 5: Commit** `feat(web): public profit calculator`.

---

### Task 12: Account settings + fee overrides

**Files:** Create `web/views/settings.py`, `templates/settings.html`, `partials/override_row.html`, forms `AccountSettingsForm`, `FeeOverrideForm`, `tests/web/test_settings.py`

**Interfaces:** `GET/POST /settings/`: account name, `vat_registered`, `target_margin_pct`, `thin_margin_pct` (0–99.99). Overrides are listed and can be added or deleted via HTMX (`settings/overrides/new/`, `settings/overrides/<pk>/delete/`).

- [ ] **Step 1: Write failing tests:** `test_toggle_vat_changes_breakdown` (registered → 9.24, unregistered → 18.12 on the detail page); `test_threshold_validation`; `test_override_changes_breakdown` (payment_pct override applied); `test_override_isolation_404`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS. **Step 5: Commit** `feat(web): account settings and fee overrides`.

---

### Task 13: Demo data + end-to-end check

**Files:** Create `catalog/management/commands/seed_demo.py`, `tests/catalog/test_seed_demo.py`; Modify `README.md`

**Interfaces:** `manage.py seed_demo [--reset]` creates two demo sellers, `demo-electronics@hamish.local` and `demo-home@hamish.local` (password from env `DEMO_PASSWORD`, default `demo12345` in DEBUG only). Each has 8–12 products with Arabic + English names, costs (some in USD/CNY), and listings across ≥3 channels, including ≥2 loss-making and ≥2 thin-margin listings. Idempotent.

- [ ] **Step 1: Write failing tests:** `test_seed_creates_two_accounts`; `test_seed_has_loss_and_thin_listings` (via `dashboard_rows`); `test_seed_is_idempotent`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run full suite `uv run pytest -v` and `uv run ruff check .` → all green.
- [ ] **Step 5: Browser end-to-end** (claude-in-chrome): sign up → add product + USD cost → Amazon.sa and Noon listings → breakdown → target price → dashboard filters → settings VAT toggle → public calculator → switch to Arabic and check RTL on every page. Log in as the demo seller and screenshot the dashboard for the user.
- [ ] **Step 6:** README: setup, commands, demo logins. **Commit** `feat: demo data and docs`.
