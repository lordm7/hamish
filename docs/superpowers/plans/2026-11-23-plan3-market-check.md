# Market Check Implementation Plan (Plan 3)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Sellers see competitor prices for their products (found by an AI web search, confirmed by the seller), and a verdict per listing: best price / cheaper competitor / squeezed / losing, with a one-click "set price", a bell, a Market page, a dashboard column, a weekly check and a weekly email.

**Architecture:** A provider-agnostic `ai/` package (plain Python: `OfferSearchProvider` protocol, a deterministic `FakeOfferProvider`, a `GeminiSearchProvider` over the allow-listed httpx client) feeds a new Django app `market/` (account-owned offers, price history, checks, alert dismissals, a global daily search budget, a weekly job). The verdict is a pure function in `pricing/market.py`; profit at a competitor's price comes from the existing engine via a new `catalog.services.listing_breakdown_at`. UI follows the existing HTMX section pattern.

**Tech Stack:** Python 3.14, Django 5.2, HTMX, Tailwind, PostgreSQL, httpx, pytest. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-11-23-market-check-design.md` (read it first; sections 6, 6b and 6c are binding).

## Global Constraints
- Branch: `feat/plan3-market-check`, merged locally into `main` at the end (no remote).
- Every new seller-owned model inherits `accounts.models.AccountOwned`; views load rows only with `get_owned_or_404(..., account=request.account, pk=pk)`; never raw `.objects` in views. Management commands use `.unscoped()` explicitly.
- Invariant 8b: no query aggregates offers across accounts. Offers, confirmations and rejections are per account.
- Invariant 8c: the only new outbound host is `generativelanguage.googleapis.com`, via `integrations.http.client(...)`. Hamish never fetches competitor pages.
- Sent to the search provider: ONLY `name_ar`, `name_en`, `brand`, `model_number`, `barcode`. Never costs, prices, margins, sales, SKU or store data.
- Demo accounts (`Account.is_demo`) always use `FakeOfferProvider` and never spend the budget.
- Only SAR offers are kept. Prices compare as VAT-inclusive shelf prices; the UI says "delivery not included".
- A confirmed offer counts toward a verdict only if `last_seen` is within the last **14 days** (`FRESH_DAYS = 14`).
- Weekly cadence: a product is due when its last successful check is older than **7 days** (`RECHECK_DAYS = 7`).
- Settings/env (with defaults): `MARKET_PROVIDER="fake"` (`fake|gemini`), `GEMINI_API_KEY=""`, `GEMINI_MODEL="gemini-2.5-flash"`, `MARKET_SEARCH_DAILY_LIMIT=20`, `MARKET_MANUAL_PER_ACCOUNT_DAILY=3`. `gemini` without a key falls back to fake.
- Budget day = Riyadh local date (`timezone.localdate()`; `TIME_ZONE="Asia/Riyadh"`).
- UI rules from CLAUDE.md: logical CSS only; amounts via `partials/amount.html`; status = colour + icon + word; every string in `{% translate %}`/`gettext` AND translated in `locale/ar/LC_MESSAGES/django.po` (compile the `.mo`; `tests/web/test_i18n.py` fails on any untranslated entry). Arabic term: Market check = "فحص السوق" (add to `docs/i18n-glossary.md`).
- HTMX: errors return 200 + partial; success returns the section; messages out-of-band into `#messages`. GET views that branch on HX-Request use `vary_on_htmx()`.
- Plain, well-commented code (the user explains it in interviews).
- Test command: `uv run pytest -v` (docker db up). Lint: `uv run ruff check .`. Both must be clean at the end of every task.

## Review Focus
1. **Messy model output** (prices as `"1,299.00"`, `"١٢٩"`, `129`, `"129 SAR"`; currency missing; JSON inside a ```json fence; non-JSON text) → parsed when unambiguous, otherwise the offer (or whole answer) is dropped, never crashes. Tests in Task 1 (`parse_price`) and Task 10 (fenced/invalid JSON).
2. **The same offer under different URL forms** (`http`/`https`, `www.`, trailing slash, `utm_*`/`ref` query params, `#fragment`) → one `CompetitorOffer`. Test in Task 1 (`normalise_url`) and Task 3 (merge).
3. **A rejected offer reappearing** in a later search → stays rejected, gets no new price row, never shown again. Test in Task 3.
4. **Listing price exactly equal to the cheapest competitor** → "best", no headroom. **Only stale confirmed offers** → "nodata". Tests in Task 4.
5. **Budget edges**: limit reached → manual check refused with the "next check tomorrow" message and no provider call; per-account manual limit; fake provider never spends. Tests in Task 2 and Task 5.

---

### Task 1: `ai/` package — offer types, validation helpers, fake provider

**Files:**
- Create: `ai/__init__.py`, `ai/offers.py`, `ai/validation.py`, `ai/fake.py`
- Test: `tests/ai/__init__.py`, `tests/ai/test_validation.py`, `tests/ai/test_fake.py`

`ai/` is a plain package (no models, not in INSTALLED_APPS), no Django imports except none at all.

**Interfaces:**
- Produces (`ai/offers.py`):
  - `@dataclass(frozen=True) class OfferQuery: name_ar: str; name_en: str; brand: str; model_number: str; barcode: str` with `def has_identifiers(self) -> bool` (any of brand/model_number/barcode non-blank).
  - `@dataclass(frozen=True) class FoundOffer: url: str; title: str; store_name: str; price: Decimal` (SAR, already validated).
  - `@dataclass(frozen=True) class SearchResult: offers: tuple[FoundOffer, ...]; dropped: int; provider: str; model: str`.
  - `class SearchFailed(Exception)` with attribute `code: str` (`"timeout" | "http_error" | "bad_response"`).
  - `class OfferSearchProvider(Protocol)`: `name: str`; `uses_budget: bool`; `def search(self, query: OfferQuery) -> SearchResult`.
- Produces (`ai/validation.py`):
  - `normalise_url(url: str) -> str | None` — https scheme, lower-case host without `www.`, path without trailing slash (except `/`), drops fragment and query keys starting `utm_` plus `ref`, `fbclid`, `gclid`; keeps other query keys sorted. `None` for non-http(s) or no host.
  - `domain_of(url: str) -> str` — host without `www.`.
  - `platform_for(domain: str) -> str` — one of `amazon_sa` (`amazon.sa`), `noon` (`noon.com`), `salla` (`salla.sa`, `*.salla.sa`), `zid` (`zid.store`, `*.zid.store`), `shopify` (`*.myshopify.com`), `instagram`, `tiktok`, `web` (anything else).
  - `parse_price(value: object) -> Decimal | None` — accepts int/float/str; strips `SAR`, `ر.س`, `ريال`, spaces; uses `pricing.money.parse_money` (Arabic digits, thousands separators); returns `None` if unparsable or `<= 0`; rounds to halalas.
  - `validate_offers(raw: list[dict], source_domains: set[str]) -> tuple[list[FoundOffer], int]` — keeps an item only if: `url` normalises, its domain equals or is a subdomain of a domain in `source_domains`, `parse_price(item["price"])` is not None, and `item.get("currency", "SAR")` upper-cased is `"SAR"`. Merges duplicates by normalised URL (first wins). Returns `(kept, dropped_count)`.
- Produces (`ai/fake.py`): `class FakeOfferProvider` (`name="fake"`, `uses_budget=False`), `__init__(self, catalog: dict[str, list[FoundOffer]] | None = None)`; `search` returns `catalog[query.name_en]` when present, otherwise three deterministic offers (noon, amazon.sa, a `*.salla.sa` store) with prices derived from `zlib.crc32` of `name_en or name_ar` (range 50.00–500.00), so the same query always gives the same result. `model="fake-1"`.

- [ ] **Step 1: Write failing tests** in `tests/ai/test_validation.py`:
  - `test_normalise_url_variants`: `"http://www.noon.com/saudi-en/x/?utm_source=a#top"`, `"https://noon.com/saudi-en/x"` and `"https://noon.com/saudi-en/x/?ref=abc"` all → `"https://noon.com/saudi-en/x"`; `"ftp://a.com/x"` → `None`; `"https://a.com/p?b=2&a=1"` → `"https://a.com/p?a=1&b=2"`.
  - `test_platform_for`: `amazon.sa→amazon_sa`, `noon.com→noon`, `techzone.salla.sa→salla`, `shop.zid.store→zid`, `x.myshopify.com→shopify`, `instagram.com→instagram`, `tiktok.com→tiktok`, `extra.com→web`.
  - `test_parse_price`: `129→Decimal("129.00")`, `"1,299.00"→Decimal("1299.00")`, `"١٢٩"→Decimal("129.00")`, `"129 SAR"→Decimal("129.00")`, `"129 ر.س"→Decimal("129.00")`, `"free"→None`, `0→None`, `"-5"→None`.
  - `test_validate_keeps_only_grounded_sar_offers`: sources `{"noon.com", "amazon.sa"}`; raw items: noon SAR 99 (kept), `www.amazon.sa` 124 (kept), `fake-shop.com` 80 (dropped: not a source), noon USD 30 (dropped), noon price `"n/a"` (dropped), duplicate of the first noon url with `?utm_x=1` (merged, not counted as dropped) → 2 kept, 3 dropped.
- [ ] **Step 2:** `tests/ai/test_fake.py`: `test_fake_is_deterministic` (same query twice → equal results, 3 offers, all prices 50–500), `test_fake_uses_catalog` (catalog keyed by name_en wins), `test_fake_spends_no_budget` (`uses_budget is False`).
- [ ] **Step 3:** Run `uv run pytest tests/ai -v` → FAIL (modules missing).
- [ ] **Step 4:** Implement the three modules per Interfaces.
- [ ] **Step 5:** Run `uv run pytest tests/ai -v` → PASS; `uv run ruff check .` clean.
- [ ] **Step 6: Commit** `feat(ai): offer search types, validation helpers, fake provider`.

---

### Task 2: `market` app — models, account fields, daily budget, provider choice

**Files:**
- Create: `market/__init__.py`, `market/apps.py`, `market/models.py`, `market/budget.py`, `market/providers.py`, `market/admin.py`, `market/migrations/0001_initial.py` (makemigrations)
- Modify: `accounts/models.py` (Account: `is_demo`, `market_email`) + new accounts migration; `config/settings.py` (INSTALLED_APPS `"market"`, the five env settings); `.env.example`, `.env.production.example`
- Test: `tests/market/__init__.py`, `tests/market/test_models.py`, `tests/market/test_budget.py`, `tests/market/test_providers.py`

**Interfaces:**
- Consumes: Task 1 types; `FakeOfferProvider`.
- Produces:
  - `Account.is_demo = BooleanField(default=False)` (set only by seed_demo); `Account.market_email = BooleanField(default=True)`.
  - `market.models.FRESH_DAYS = 14`, `RECHECK_DAYS = 7`.
  - `CompetitorOffer(SameAccountProductMixin, AccountOwned)`: `product` FK (CASCADE, `related_name="competitor_offers"`), `url` (normalised, max 500), `domain` (200), `platform` (20, choices from `platform_for` values), `store_name` (200, blank), `title` (300, blank), `status` (`pending|confirmed|rejected`, default pending), `latest_price` (money), `first_seen` (auto_now_add), `last_seen` (DateTime). UniqueConstraint (`product`, `url`).
  - `OfferPrice(AccountOwned)`: `offer` FK (CASCADE, `related_name="prices"`), `price`, `seen_at`.
  - `MarketCheck(SameAccountProductMixin, AccountOwned)`: `product` FK (CASCADE, `related_name="market_checks"`), `trigger` (`manual|weekly`), `status` (`done|failed|skipped_budget`), `started_at`, `finished_at` (null), `found`, `kept`, `dropped` (PositiveInteger, default 0), `provider`, `model` (blank), `error_code` (blank). No raw model output.
  - `PriceAlertDismissal(AccountOwned)`: `listing` OneToOne (CASCADE, `related_name="market_dismissal"`), `cheapest_at_dismissal` (money), `created_at`.
  - `SearchBudgetDay(models.Model)` (GLOBAL, not account data): `day` (DateField, unique), `used` (PositiveInteger, default 0).
  - `market.budget.try_spend() -> bool` — in `transaction.atomic()`, `select_for_update` on today's row (get_or_create), refuses when `used >= settings.MARKET_SEARCH_DAILY_LIMIT`, else increments.
  - `market.budget.remaining_today() -> int`.
  - `market.budget.manual_checks_left(account) -> int` — `MARKET_MANUAL_PER_ACCOUNT_DAILY` minus today's `MarketCheck` rows for the account with `trigger="manual"` and status `done` or `failed`.
  - `market.providers.provider_for(account) -> OfferSearchProvider` — `account.is_demo` → `FakeOfferProvider(DEMO_CATALOG)` (import `market.demo.DEMO_CATALOG`; create `market/demo.py` now with `DEMO_CATALOG: dict = {}`, Task 9 fills it); `MARKET_PROVIDER == "gemini"` and `GEMINI_API_KEY` → `GeminiSearchProvider` (import lazily; until Task 10 exists, treat as fake); otherwise `FakeOfferProvider()`.
  - `market.providers.query_for(product) -> OfferQuery` — exactly the five public fields.

- [ ] **Step 1: Failing tests** `tests/market/test_models.py`: `test_offer_scoped` (unscoped evaluation raises, `for_account` sees only own rows, as in `tests/integrations/test_foundation.py::test_connection_scoped`); `test_offer_must_match_product_account` (saving with another account's product raises ValidationError); `test_offer_url_unique_per_product`; `test_new_models_in_privacy_export` (`privacy.services.owned_models()` includes CompetitorOffer, OfferPrice, MarketCheck, PriceAlertDismissal).
- [ ] **Step 2: Failing tests** `tests/market/test_budget.py` (use `settings` fixture, limit 2): `test_try_spend_until_limit` (True, True, False; `remaining_today()==0`); `test_new_day_resets` (row for yesterday with used=2 → today True); `test_manual_checks_left_counts_today_only` (limit 3; two manual done today + one yesterday + one weekly today → 1 left).
- [ ] **Step 3: Failing tests** `tests/market/test_providers.py`: `test_demo_account_gets_fake_even_with_key` (settings gemini + key, `is_demo=True` → `name == "fake"`); `test_no_key_falls_back_to_fake`; `test_query_has_only_public_fields` (`OfferQuery` field names == {name_ar, name_en, brand, model_number, barcode}; a product with cost/sku/listing price produces a query whose `repr` contains none of the SKU or price strings).
- [ ] **Step 4:** Run `uv run pytest tests/market -v` → FAIL.
- [ ] **Step 5:** Implement models, migrations (`uv run python manage.py makemigrations accounts market`), budget, providers, settings + env examples (comment each variable), a read-only admin for the four account models plus `SearchBudgetDay`.
- [ ] **Step 6:** Run `uv run pytest -v` → all PASS (incl. existing privacy export/delete tests); ruff clean.
- [ ] **Step 7: Commit** `feat(market): models, daily search budget, provider choice`.

---

### Task 3: Running a check — record offers, confirm, reject

**Files:**
- Create: `market/services.py`
- Test: `tests/market/test_services_check.py`

**Interfaces:**
- Consumes: Task 2 models/budget/providers; Task 1 `SearchFailed`, `normalise_url`, `domain_of`, `platform_for`.
- Produces (`market/services.py`):
  - `class BudgetExhausted(Exception)`, `class ManualLimitReached(Exception)`.
  - `run_check(product, trigger: str, provider: OfferSearchProvider | None = None) -> MarketCheck` — provider defaults to `provider_for(product.account)`. For `trigger="manual"`: raise `ManualLimitReached` if `manual_checks_left == 0` (checked first, no row written). If `provider.uses_budget` and not `try_spend()`: manual → raise `BudgetExhausted`; weekly → save a `skipped_budget` check and return it. Then call `provider.search(query_for(product))`; on `SearchFailed` save status `failed` with `error_code` (budget stays spent: the provider counted it). On success `record_offers(product, result.offers, now)` and save `done` with counts (`found = kept + dropped`).
  - `record_offers(product, offers: Iterable[FoundOffer], seen_at) -> None` — per offer: skip if `domain_of(url)` equals the account's active Salla `StoreConnection.store_domain` (the seller's own store; compare without `www.`); get or create by (`product`, normalised url); rejected → touch nothing; otherwise update `latest_price`, `last_seen`, `title`, `store_name`, and add an `OfferPrice` row.
  - `set_offer_status(offer, status: Literal["confirmed", "rejected"]) -> None`.
  - `last_done_check(product) -> MarketCheck | None`.

- [ ] **Step 1: Failing tests** (use a tiny stub provider class in the test file with `uses_budget=True` and a call counter, plus `FakeOfferProvider`):
  - `test_check_records_pending_offers_and_prices` (3 offers → 3 pending, 3 OfferPrice rows, check `done`, kept=3).
  - `test_second_check_updates_price_and_history` (same URL, new price → 1 offer, latest_price updated, 2 OfferPrice rows).
  - `test_rejected_offer_stays_rejected` (reject, run again → status rejected, still 1 OfferPrice row, latest_price unchanged).
  - `test_url_variants_merge` (`https://noon.com/x` then `http://www.noon.com/x/?utm_a=1` → 1 offer).
  - `test_own_store_domain_skipped` (active StoreConnection with `store_domain="myshop.salla.sa"`; offer on that domain not stored).
  - `test_manual_limit_reached_raises_and_calls_nothing` (limit 1, one manual done today → `ManualLimitReached`, stub not called, no new check row).
  - `test_budget_exhausted_manual_raises_weekly_skips` (limit 0: manual → `BudgetExhausted` and stub not called; weekly → check with status `skipped_budget`).
  - `test_fake_provider_does_not_spend_budget` (limit 0, fake provider, manual → `done`).
  - `test_search_failed_saves_failed_check` (stub raises `SearchFailed("timeout")` → status `failed`, `error_code="timeout"`, budget used=1).
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run `uv run pytest tests/market -v` → PASS; ruff clean.
- [ ] **Step 5: Commit** `feat(market): run a market check, record offers, confirm and reject`.

---

### Task 4: The verdict — pure rules, profit at a price, alerts

**Files:**
- Create: `pricing/market.py`
- Modify: `catalog/services.py` (add `listing_breakdown_at`), `market/services.py`
- Test: `tests/pricing/test_market_verdict.py`, `tests/catalog/test_services.py` (add), `tests/market/test_services_verdict.py`

**Interfaces:**
- Produces (`pricing/market.py`, no Django):
  - `VerdictKind = Literal["best", "cheaper", "squeezed", "losing", "nodata"]`; `ALERT_KINDS = ("cheaper", "squeezed", "losing")`.
  - `@dataclass(frozen=True) class Verdict: kind; competitor_price: Decimal | None; profit: Decimal | None; margin_pct: Decimal | None; headroom_price: Decimal | None; headroom_gain: Decimal | None; upper_bound: bool; can_set_price: bool`.
  - `market_verdict(listing_price: Decimal, cheapest: Decimal | None, at_cheapest: Breakdown | None, target_margin_pct: Decimal, upper_bound: bool, at_headroom: Breakdown | None = None, at_listing: Breakdown | None = None) -> Verdict` with rules, in order:
    1. `cheapest is None` → `nodata`.
    2. `listing_price <= cheapest` → `best`; `headroom_price = cheapest - 1` only if `> listing_price` and not `upper_bound` and both `at_headroom`/`at_listing` given; `headroom_gain = at_headroom.profit - at_listing.profit`. `can_set_price=False`.
    3. `at_cheapest.profit <= 0` → `losing`.
    4. `at_cheapest.margin_pct is None or < target_margin_pct` → `squeezed`.
    5. else `cheaper`; `can_set_price = not upper_bound`.
    `competitor_price = cheapest` for every kind except `nodata`. `profit`/`margin_pct` come from `at_cheapest` (for `best`, from `at_listing` when given).
- Produces (`catalog/services.py`): `listing_breakdown_at(listing: Listing, price: Decimal, on: date | None = None) -> Breakdown` — the listing's breakdown at another price: `_engine_inputs`, then `_actuals_as_rates(fees, listing, on)` (actual referral/payment become rates, as for the target price), then `breakdown(replace(inputs, price=price), ...)`.
- Produces (`market/services.py`):
  - `fresh_confirmed_prices(product, today) -> list[Decimal]` — sorted ascending, confirmed offers with `last_seen.date() >= today - FRESH_DAYS`.
  - `listing_verdict(listing, prices: list[Decimal] | None = None, today=None) -> Verdict` — `cheapest = prices[0]`; computes `at_cheapest` via `listing_breakdown_at`; `upper_bound` = `"fees_incomplete" in warnings or no cost` (same rule as `web.breakdown.card_context`/dashboard `upper_bound`); for `best`, computes `at_listing` and `at_headroom`.
  - `alert_is_active(listing, verdict) -> bool` — kind in `ALERT_KINDS` and not (a `PriceAlertDismissal` exists and `verdict.competitor_price >= cheapest_at_dismissal`).
  - `dismiss_alert(listing, verdict) -> None` (update_or_create with `verdict.competitor_price`).
  - `bell_count(account, today=None) -> int` — pending offers + listings with an active alert. Loads offers once per account (no per-listing offer queries).

- [ ] **Step 1: Failing pure tests** `tests/pricing/test_market_verdict.py` (build `Breakdown` objects with the existing helpers in `tests/pricing/test_breakdown.py` or via `pricing.engine.breakdown` with simple inputs; target 20%):
  - `test_no_prices_is_nodata`.
  - `test_equal_price_is_best_without_headroom` (listing 99, cheapest 99).
  - `test_best_with_headroom` (listing 115, cheapest 124 → headroom 123.00, gain = profit(123) − profit(115)).
  - `test_best_upper_bound_has_no_headroom`.
  - `test_cheaper_meets_target_can_set_price` (margin 21%).
  - `test_cheaper_upper_bound_cannot_set_price`.
  - `test_squeezed_below_target` (margin 6%), `test_margin_none_is_squeezed`.
  - `test_losing_at_zero_or_negative_profit` (profit 0 and −4 → losing; also when upper_bound).
- [ ] **Step 2: Failing service tests**: `tests/catalog/test_services.py::test_listing_breakdown_at_uses_other_price` (same as `listing_breakdown` when price equals listing price; actual referral scales with price like the target search). `tests/market/test_services_verdict.py`: `test_stale_confirmed_offer_ignored` (last_seen 15 days ago → nodata), `test_pending_offers_never_count`, `test_cheapest_across_platforms_used`, `test_dismissal_hides_until_cheaper` (dismiss at 99; cheapest 99 → inactive; new confirmed 95 → active), `test_bell_counts_pending_and_alerts`, `test_bell_ignores_other_accounts`.
- [ ] **Step 3:** Run → FAIL. **Step 4:** Implement. **Step 5:** `uv run pytest tests/pricing tests/catalog tests/market -v` → PASS; ruff clean.
- [ ] **Step 6: Commit** `feat(market): verdict rules, profit at a competitor price, alerts`.

---

### Task 5: Product page — Market check section, check / confirm / reject

**Files:**
- Create: `web/views/market.py`, `web/templates/partials/market_section.html`, `web/templates/partials/market_offer_row.html`, `web/templates/partials/market_verdict.html`
- Modify: `web/urls.py`, `web/templates/products/<detail template>` (include the section after the listings section), `web/views/products.py` (detail context), `locale/ar/LC_MESSAGES/django.po` + `.mo`, `docs/i18n-glossary.md`
- Test: `tests/web/test_market.py`, `tests/web/test_isolation.py` (extend `URLS_WITH_PK`)

**Interfaces:**
- Consumes: Task 3 `run_check`, `set_offer_status`, `BudgetExhausted`, `ManualLimitReached`, `last_done_check`; Task 4 `listing_verdict`, `alert_is_active`, `fresh_confirmed_prices`; `market.budget.manual_checks_left`.
- Produces:
  - `market_context(request, product) -> dict` in `web/views/market.py`: `product`, `pending` and `confirmed` offers (confirmed sorted by price, each with `is_fresh`), `last_check`, `checks_left`, `verdicts`: list of `(listing, verdict, alert_active)` for each listing, `is_demo_data` (provider name == "fake").
  - Section id `MARKET_SECTION = "market-section"`; every action below returns `section_response(...)` with this section (HTMX) or redirects to the product page (no JS).
  - URLs (POST only, owner or member, all `get_owned_or_404`): `products/<pk>/market/check/` name `market_check`; `offers/<pk>/confirm/` name `offer_confirm`; `offers/<pk>/reject/` name `offer_reject`.
  - Messages (exact English copy, translated): budget → "Daily search limit reached. Next check tomorrow."; manual limit → "You've used today's manual checks. Next check tomorrow."; failed → "The search didn't work this time. Please try again later."; done → "Market check done: %(count)s new matches to review."
  - Section shows: last checked date + "Google search" (or "Demo data" badge when fake), "Check now" button with `hx-indicator` and "Searching… this can take up to 30 seconds", "Is this your product?" rows (platform, store, title, price via amount partial, external link `rel="noopener noreferrer" target="_blank"`, Yes / No buttons), confirmed rows (with "not seen recently" for stale), per-listing verdict block (`market_verdict.html`, colour + icon + word, the gist messages from spec §2 table, "at most" muted wording from spec §6b), and "Prices as shown, delivery not included."

- [ ] **Step 1: Failing tests** `tests/web/test_market.py` (force_login, fake provider default):
  - `test_check_now_htmx_returns_section_with_pending_rows`.
  - `test_check_now_without_js_redirects_to_product`.
  - `test_confirm_then_verdict_shows` (confirm a cheaper offer → section contains "Cheaper competitor" and the competitor price).
  - `test_reject_removes_row`.
  - `test_budget_message` (patch provider to a budgeted stub, limit 0 → message text present, stub not called).
  - `test_manual_limit_message`.
  - `test_demo_data_badge_with_fake_provider`.
  - `test_get_not_allowed` (GET on the three URLs → 405).
- [ ] **Step 2:** Extend `URLS_WITH_PK` with `("market_check", "product")`, `("offer_confirm", "offer")`, `("offer_reject", "offer")`; give seller B a `CompetitorOffer` in the `setup` fixture; adjust `expected_status` so these POST-only URLs answer 405 to GET for every id.
- [ ] **Step 3:** Run → FAIL. **Step 4:** Implement views, templates, urls; add Arabic translations; compile `.mo` (CLAUDE.md i18n command). **Step 5:** `uv run pytest -v` → all PASS (incl. `test_i18n.py`); ruff clean.
- [ ] **Step 6: Commit** `feat(web): market check section on the product page`.

---

### Task 6: "Set price" and "Not now" on a verdict

**Files:**
- Modify: `web/views/market.py`, `web/urls.py`, `partials/market_verdict.html`, `.po`/`.mo`
- Test: `tests/web/test_market.py` (add), `tests/web/test_isolation.py` (add URLs)

**Interfaces:**
- Consumes: Task 4 `listing_verdict`, `dismiss_alert`.
- Produces: POST `listings/<pk>/market/set-price/` name `market_set_price`; POST `listings/<pk>/market/dismiss/` name `market_dismiss`. Both return the market section, and set-price ALSO swaps `#listings-section` out of band (the profit card changes).
  - Set price: recompute `listing_verdict(listing)` on the server; only if `verdict.can_set_price` set `listing.price = verdict.competitor_price` and save; the price is NEVER read from POST. Otherwise message "There's no safe price to suggest right now." and no change. Success message: "Price set to %(price)s in Hamish. Change it on %(channel)s too." plus, when `listing.product.source == "salla"`, " The nightly Salla sync will put the old price back until you change it on Salla."
  - Dismiss: only when `alert_is_active`; `dismiss_alert(listing, verdict)`.

- [ ] **Step 1: Failing tests**: `test_set_price_uses_server_price` (POST with `price=1` in the body → listing price becomes the competitor price, not 1); `test_set_price_refused_when_squeezed`; `test_set_price_refused_when_upper_bound` (no cost); `test_set_price_salla_reminder`; `test_set_price_swaps_listings_oob` (response contains `id="listings-section"` with `hx-swap-oob`); `test_dismiss_hides_alert_until_cheaper`. Isolation: add both URLs (`"listing"` objects).
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement + translations. **Step 4:** `uv run pytest -v` → PASS; ruff clean.
- [ ] **Step 5: Commit** `feat(web): set price from a verdict, dismiss a market alert`.

---

### Task 7: Market page, bell, weekly-email setting

**Files:**
- Create: `web/templates/market.html`, `market/context_processors.py`
- Modify: `web/views/market.py` (`MarketView`), `web/urls.py` (`market/` name `market`), `web/templates/partials/nav.html` (bell link with count, `aria-label` "Market check: %(count)s items need attention"), `config/settings.py` (context processor), `web/forms.py::AccountSettingsForm` (add `market_email`, label "Weekly market email"), `.po`/`.mo`
- Test: `tests/web/test_market_page.py`, `tests/web/test_settings.py` (add)

**Interfaces:**
- Consumes: Task 4 `bell_count`, Task 5 `market_context` and the `market_section.html` partial.
- Produces:
  - `market.context_processors.market_bell(request) -> dict` → `{"market_bell_count": int}` only when `request.account` is set (else `{}`); one call to `bell_count`.
  - `MarketView` (GET, `AccountRequiredMixin`): products of the account that have pending offers or an active alert, each rendered with the same `market_section.html` (so all Task 5/6 actions work here too), plus "Searches left today: N" (`manual_checks_left`) and an empty state "Nothing needs your attention. Hamish checks your products every week."

- [ ] **Step 1: Failing tests**: `test_market_page_lists_only_attention_products`; `test_market_page_other_account_invisible`; `test_bell_count_in_nav` (2 pending + 1 alert → "3"); `test_bell_absent_when_logged_out`; `test_market_email_setting_saves` (owner POST `market_email` unchecked → False).
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement + translations. **Step 4:** `uv run pytest -v` → PASS (incl. i18n "no English words on Arabic pages"); ruff clean.
- [ ] **Step 5: Commit** `feat(web): market page, notification bell, weekly email setting`.

---

### Task 8: Dashboard — market verdict column and filter

**Files:**
- Modify: `market/services.py` (bulk helper), `web/views/dashboard.py`, `web/templates/partials/dashboard_table.html`, `web/templates/dashboard.html`, `.po`/`.mo`
- Test: `tests/web/test_dashboard.py` (add), `tests/market/test_services_verdict.py` (add)

**Interfaces:**
- Produces: `market.services.verdicts_for_rows(account, listings, today=None) -> dict[int, Verdict]` (keyed by listing id) — ONE query for the account's fresh confirmed offers grouped by product in Python; then `listing_verdict(listing, prices=...)` per listing (no per-listing offer queries).
- Dashboard: column "Market" (badge with the verdict word; "—" for nodata); GET `?market=` with values `best|cheaper|squeezed|losing|nodata` (unknown values ignored, like `status`); kept in `url_with`, the htmx swap and push-url.

- [ ] **Step 1: Failing tests**: `test_dashboard_shows_market_badge`; `test_dashboard_filters_by_market`; `test_unknown_market_filter_ignored`; `test_verdicts_for_rows_query_count` (`django_assert_max_num_queries`: offers loaded in one query regardless of listing count — compare 2 vs 6 listings, same offer-query count).
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement + translations. **Step 4:** `uv run pytest -v` → PASS; ruff clean.
- [ ] **Step 5: Commit** `feat(web): market verdict on the dashboard`.

---

### Task 9: Weekly job, weekly email, demo data

**Files:**
- Create: `market/selection.py`, `market/emails.py`, `market/management/__init__.py`, `market/management/commands/__init__.py`, `market/management/commands/run_market_checks.py`, `web/templates/market/email/weekly_summary.txt`, `web/templates/market/email/weekly_summary_subject.txt`, `.github/workflows/market-checks.yml`
- Modify: `market/demo.py` (`DEMO_CATALOG`), `catalog/management/commands/seed_demo.py` (set `is_demo=True`; seed offers), `.po`/`.mo`
- Test: `tests/market/test_selection.py`, `tests/market/test_emails.py`, `tests/market/test_command.py`, `tests/catalog/test_seed_demo.py` (add)

**Interfaces:**
- Produces:
  - `market.selection.weekly_queue(today: date, limit: int) -> list[Product]` (unscoped, command-only) — products that have ≥1 listing, whose account is NOT demo, has a member with a verified allauth `EmailAddress`, and a member with `last_login` within 60 days; and whose last `done` check is older than `RECHECK_DAYS` (or none). Per account order: products with identifiers first (`OfferQuery.has_identifiers`), then oldest last check (never-checked first). Accounts interleaved round-robin (account A #1, B #1, A #2, …). Truncated to `limit`.
  - `run_market_checks` command: `--limit` (default `remaining_today()`), `--account ID`, `--summaries` (send weekly emails after checking). Runs `run_check(product, "weekly")` per queued product; stops when a check comes back `skipped_budget`; one failure never stops the loop (as `sync_stores`). Prints "Checked N product(s), F failed, S skipped (budget)."
  - `market.emails.weekly_summary(account, today) -> dict` → counts per verdict kind over all listings + `pending` count; `send_weekly_summaries(today) -> int` — accounts with `market_email=True`, not demo, a verified email, and at least one alert or pending match; plain-text email rendered in Arabic (`translation.override(settings.LANGUAGE_CODE)`), link to the Market page (absolute URL from `settings.SITE_URL` if it exists; otherwise add `SITE_URL` env setting, default `http://localhost:8000`, and document it).
  - Workflow `market-checks.yml`: daily `cron: "0 2 * * *"` runs `run_market_checks`; on Sundays (`"0 3 * * 0"`) runs `run_market_checks --summaries --limit 0`. Same secrets as `sync-stores.yml` plus `GEMINI_API_KEY`, `MARKET_PROVIDER`, `EMAIL_URL`, `SITE_URL`.
  - Demo: `DEMO_CATALOG` keyed by the demo products' `name_en`, with offers on noon / amazon.sa / a salla store chosen so the demo shows every verdict (best with headroom, cheaper, squeezed, losing, nodata) and at least 2 pending matches; seed_demo marks some confirmed (`last_seen` = now) and leaves the rest pending, writing `OfferPrice` rows and one `done` `MarketCheck` per seeded product (provider "fake"). `--reset` wipes them with the account.

- [ ] **Step 1: Failing tests** `test_selection.py`: `test_skips_products_without_listings`, `test_skips_demo_unverified_and_dormant_accounts`, `test_recently_checked_not_due` (checked 3 days ago → not queued; 8 days → queued), `test_identifiers_first_then_oldest`, `test_round_robin_across_accounts`, `test_limit_truncates`.
- [ ] **Step 2: Failing tests** `test_command.py`: `test_command_runs_queue_and_reports` (fake provider), `test_command_stops_on_budget` (budgeted stub, limit 1, 3 due → 1 checked, loop stops), `test_one_failure_does_not_stop` (stub fails on the first product).
- [ ] **Step 3: Failing tests** `test_emails.py`: `test_summary_counts`, `test_sends_only_to_opted_in_verified_with_news` (`mail.outbox` length), `test_email_is_arabic`.
- [ ] **Step 4: Failing test** in `tests/catalog/test_seed_demo.py`: `test_demo_has_every_market_verdict_and_pending_matches` (after `seed_demo`, the electronics + home accounts together produce all five verdict kinds via `listing_verdict`, ≥2 pending offers, `is_demo=True`), `test_seed_demo_never_calls_a_real_provider` (patch `GeminiSearchProvider.search` to raise; seeding succeeds).
- [ ] **Step 5:** Run → FAIL. **Step 6:** Implement + translations. **Step 7:** `uv run pytest -v` → PASS; ruff clean.
- [ ] **Step 8: Commit** `feat(market): weekly checks, weekly email, demo market data`.

---

### Task 10: Gemini provider (built and tested offline; the live spike waits for the key)

**Files:**
- Create: `ai/gemini.py`, `tests/ai/fixtures/gemini_ok.json`, `tests/ai/fixtures/gemini_fenced.json`, `tests/ai/fixtures/gemini_not_json.json`
- Modify: `integrations/http.py` (add `"generativelanguage.googleapis.com"` to `ALLOWED_HOSTS`; add `timeout: float = TIMEOUT_SECONDS` parameter to `client()`), `scripts/docker-entrypoint.sh` (gunicorn `--timeout 60`, so an inline 30 s search isn't killed by gunicorn's default 30 s worker timeout), `tests/integrations/test_foundation.py` (allowlist test), `market/providers.py` (real import), `docs/privacy/record-of-processing.md`, `.env.example`, `.env.production.example`, `docs/deploy.md`, `CLAUDE.md` (Key Paths + Commands)
- Test: `tests/ai/test_gemini.py`

**Interfaces:**
- Produces: `class GeminiSearchProvider` (`name="gemini"`, `uses_budget=True`), `__init__(self, api_key: str, model: str, http: httpx.Client | None = None)`; `http` defaults to `integrations.http.client(timeout=30)`.
  - `search(query)`: POST `https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent`, header `x-goog-api-key: <key>` (never in the URL), body `{"contents": [{"parts": [{"text": prompt}]}], "tools": [{"google_search": {}}]}`.
  - `build_prompt(query: OfferQuery) -> str` (module function): asks for current offers **in Saudi Arabia, in SAR**, for exactly this product (not bundles, used, refurbished or other variants), using every non-blank identifier, and to answer ONLY with a JSON array of `{"url", "title", "store", "price", "currency"}`.
  - Parsing: text = concatenated `candidates[0].content.parts[*].text`; strip a ```json fence; `json.loads`; not a list → `SearchFailed("bad_response")`. Source domains = for each `groundingMetadata.groundingChunks[*].web`: `domain_of(uri)` and, because the uri is often a Google redirect link, also `title` lower-cased when it looks like a domain (contains a dot, no spaces). Then `validate_offers(raw, sources)`.
  - Errors: `httpx.TimeoutException` → `SearchFailed("timeout")`; non-2xx → `SearchFailed("http_error")`; JSON decode / missing keys → `SearchFailed("bad_response")`. The API key never appears in an exception message or log.

- [ ] **Step 1: Failing tests** `tests/ai/test_gemini.py` with `httpx.MockTransport` passed via `integrations.http.client(transport=...)`:
  - `test_request_shape` (URL host/path, `x-goog-api-key` header, key not in URL, `tools` has `google_search`, prompt contains the barcode and "SAR", and contains no price/cost).
  - `test_parses_grounded_offers` (`gemini_ok.json`: 3 items, sources with redirect uris + domain titles for noon.com and amazon.sa; the item on an unlisted domain is dropped → 2 kept, dropped 1).
  - `test_fenced_json_parsed` (`gemini_fenced.json`).
  - `test_not_json_is_bad_response` (`gemini_not_json.json` → `SearchFailed`, code `bad_response`).
  - `test_timeout_and_http_error` (MockTransport raising `httpx.ReadTimeout` → `timeout`; 429 → `http_error`; key string absent from `str(error)`).
  - `tests/integrations/test_foundation.py`: `test_client_allows_gemini_host`; existing refusal tests still pass.
  - `tests/market/test_providers.py`: `test_gemini_chosen_with_key` (non-demo account, `MARKET_PROVIDER="gemini"`, key set → `name == "gemini"`).
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement; write the fixtures by hand in the documented response shape (`candidates[].content.parts[].text`, `candidates[].groundingMetadata.groundingChunks[].web.{uri,title}`). **Step 4:** `uv run pytest -v` → PASS; ruff clean.
- [ ] **Step 5:** Docs: privacy record (what is sent to Google, why it's not personal or private data, free-tier training note); `.env*.example` and `docs/deploy.md` (the five settings, the new workflow, `SITE_URL`); `CLAUDE.md` Key Paths (`ai/`, `market/`, `pricing/market.py`, `web/views/market.py`) and Commands (`run_market_checks`).
- [ ] **Step 6: Commit** `feat(ai): Gemini search provider with grounding check`.
- [ ] **Step 7 (USER, when the key exists — not part of the branch's done criteria):** put `GEMINI_API_KEY` and `MARKET_PROVIDER=gemini` in `.env`; run one manual check on a real product; compare the real response with the fixtures; adjust parsing/prompt and replace the fixture with a trimmed real response if they differ. If free grounded search is unavailable or unusable: set `MARKET_PROVIDER=fake` and stop (spec §6c).

---

### Task 11: Whole-branch check and merge prep
- [ ] **Step 1:** `uv run pytest -v` (all pass, count noted), `uv run ruff check .` clean, `uv run python manage.py check --deploy` with production-like env (as CI does) clean, `uv run python manage.py makemigrations --check` → no changes.
- [ ] **Step 2:** `uv run python manage.py seed_demo --reset`, run the server (`runserver 0.0.0.0:8000`), and walk: demo electronics login → dashboard Market column + filter → a product's Market section → confirm / reject → set price → bell → Market page → Arabic + RTL. Note anything broken as a fix task.
- [ ] **Step 3:** Update `CLAUDE.md` Decisions/Pending (Plan 3 done, test count) and hand over to finishing-a-development-branch.
