# Hamish Plan 2: Salla Connection, PDPL, Arabic & Production Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the Plan 1 profit core into a deployable product. A seller connects their Salla store read-only; products,
costs and real sales flow in with no customer data stored. The UI is fully Arabic (the default language). The PDPL
features (privacy page, data export, account deletion) exist, and the app is production-hardened, containerised and
ready to deploy on a free host.

**Architecture:** The existing apps stay. A new `integrations/` app holds everything that talks to the outside world:
`StoreConnection` (Fernet-encrypted tokens), an allow-listed `httpx` client, the Salla OAuth views, the sync services
and the webhook endpoint. Sales are stored as non-PII `OrderLine` rows (upserted, idempotent), and the per-month
aggregates are computed from them by scoped queries. A new `privacy/` app holds the export, deletion and privacy page.
The engine stays pure; it gains only a `returns_source` label. Background work is a management command plus inline
webhook processing (no Celery).

**Tech Stack:** Python 3.14 (uv), Django 5.2 LTS, PostgreSQL 17, HTMX 2, Tailwind v4.3.3. New: `httpx`, `cryptography`
(Fernet), `gunicorn`, `whitenoise`, `django-ratelimit`. GNU gettext runs inside the Docker image only. It is not
installed on the dev PC.

**Spec:** `docs/superpowers/specs/2026-11-21-profit-core-design.md` (design v2). Research and sources are in
`docs/research/2026-11-21-integrations-and-compliance.md`. Plan 1 is
`docs/superpowers/plans/2026-11-21-plan1-foundation-and-core.md`, merged to `main` at e5e20f9.

**Covers weeks 8–12.** **Stretch, as a separate plan only if on schedule:** CSV/Excel import, AI invoice reading.

**External blocker (user action):** a Salla Partner account with ID verification, a Custom-Mode app (client id, client
secret, webhook secret) and a demo store. Every Salla task is built and tested against **recorded fixtures**
(no network in CI). Only the final manual check in Task 13 needs the real partner app. Deploying to a host also needs the
user to create the host and database accounts (Task 13).

## Rulings made while writing this plan (spec deviations; the user can override)
1. **No `ActualFeeSummary` from Salla COD fees.** The spec (§7) says Salla COD fees populate the `actual` source. A Salla
   order's `cod_fee` is what the *customer* paid on top of the order. It is not the merchant's cost from the courier or
   gateway, which Salla does not expose (research §1, "Fee / settlement data: none"). Using it as a seller fee would
   overstate fees or net to zero. Instead, COD fees are recorded on `OrderLine` and shown as information. The Salla
   actuals in Plan 2 are the **realised price** (after discounts) and the **actual return rate**. `ActualFeeSummary`
   stays for SP-API in Project 2.
   *Cost if wrong:* one service function to map cod_fee into ActualFeeSummary.payment.
2. **`OrderLine` rows instead of a stored `SalesAggregate` table.** Salla sends `order.updated` and `order.refunded` for
   orders already counted. Recomputing a stored monthly total needs the per-order contribution anyway. So we store one
   non-PII row per order item (account, order id, item id, product, date, qty, unit net price ex-VAT, discount, status,
   refunded qty, cod fee share), upsert on `(account, provider, external_order_id, external_item_id)`, and compute the
   product × channel × month aggregates with a scoped query (`sales_summary()`). This is still minimal collection: no
   customer fields, and the raw payloads are never stored or logged.
   *Cost if wrong:* add a materialised table later; the service API stays the same.
3. **Whether Salla prices include VAT is a per-connection setting** ("My Salla prices include 15% VAT", default on),
   because the product API's VAT treatment is store-configured and not reliable in the payload.
   *Cost if wrong:* one field.
4. **Webhooks are processed inline** (verify → fetch the single order or product → upsert → 200). A failure returns 500, so
   Salla retries (3 times, about 5 min apart). Free hosts don't offer reliable cron, and a queue table would hold
   resource ids for no gain. A `WebhookDelivery` log keeps only (event, merchant id, resource id, status, time) for
   idempotency and debugging, never the payload.
   *Cost if wrong:* add a queue table plus a command.
5. **Default language becomes Arabic** once Task 2 fills the translations, ending the Plan 1 ruling that kept English
   until translations existed. `/` redirects to `/ar/` unless the browser or cookie asks for English.

## Global Constraints
- All Plan 1 Global Constraints still bind: SAR, VAT 15% (`Decimal("0.15")`), Decimal halala rounding (ROUND_HALF_UP), the engine stays pure Python, `for_account()` everywhere, never invent fee numbers, every result labelled an estimate with its fee source, plain and commented code the user can explain.
- Python **3.14** for dev and CI (`.python-version`). Run uv as `python -m uv ...`. Local commands need `.env` with `DEBUG=true` or a real `SECRET_KEY`.
- **Invariant c, host allowlist:** integration HTTP calls go only through `integrations/http.py::client()`, whose allowlist is exactly `{"api.salla.dev", "accounts.salla.sa"}`. A test fails on any other host, and a static test fails if any module outside `integrations/http.py` imports `httpx` or `requests`.
- **Never write to a store:** the Salla client exposes GET methods plus the OAuth token POST only. A test asserts that no other method exists.
- **No end-customer PII persisted or logged:** the customer object, names, mobile, email, address, city and location are dropped in memory before anything is saved. A test feeds an order fixture full of PII and asserts that no PII string is stored in any table or written to any log.
- Tokens are encrypted at rest with Fernet (`FIELD_ENCRYPTION_KEY` env var, required when not DEBUG). Salla refresh tokens are **single-use**: refresh runs inside `transaction.atomic()` with `select_for_update()` on the connection row.
- Salla facts (research §1, verify against docs.salla.dev at implementation, keep fixtures from the official doc examples):
  - The authorize URL is `https://accounts.salla.sa/oauth2/auth` and the token URL is `https://accounts.salla.sa/oauth2/token`.
  - The API base is `https://api.salla.dev/admin/v2`.
  - Scopes: `offline_access products.read orders.read`. The access token lasts 14 days and the refresh token 1 month.
  - Webhook HMAC-SHA256 header: `X-Salla-Signature`.
  - On 429, honour `Retry-After`.
- Translations: every UI string is already marked. Arabic is the default `LANGUAGE_CODE = "ar"`. `.po` and `.mo` are committed, and `makemessages` / `compilemessages` run via `scripts/i18n.sh` inside the Docker image.
- The production settings checklist (CLAUDE.md Pending) is fully implemented and `manage.py check --deploy` passes in CI with production-like env.
- Free tiers only; switching to paid is config-only. Never commit secrets; `.env.example` lists every new variable with a dummy value.
- UI: keep Plan 1 design tokens and partials, use logical CSS only, give every new string a translation, and state status as colour + icon + word.

## Review Focus
1. **Single-use refresh token racing:** two requests (a sync and a webhook) refresh at the same time. The row lock means only one refresh call hits Salla, and the other reuses the new token. The connection is never left with a revoked token. (Task 6)
2. **A webhook delivered twice or out of order** (order.updated before order.created, or the same delivery twice): upserts make the result identical, and refunded quantities never go negative or double. (Task 8, Task 9)
3. **A forged or unsigned webhook**, or a webhook for a merchant id not connected to any account: 401 or 200-ignored, and nothing is written. (Task 9)
4. **Disconnect or account deletion mid-sync:** tokens are deleted and revoked, synced products remain manual-editable (disconnect) or are gone completely (deletion), and no orphan `OrderLine` rows are left. (Task 6, Task 11)
5. **Arabic numbers and bidi in mixed text:** amounts, percentages and SKUs inside Arabic sentences render in the right order (`<bdi>` or `.money`), and Arabic-Indic digits still parse in every form. (Task 2)

---

## File Structure
```
config/settings.py            production hardening, env vars, i18n default "ar", ratelimit, whitenoise
Dockerfile, .dockerignore      production image (gunicorn, gettext, collectstatic, compilemessages)
docker-compose.yml            + web service (profile "app") for running the image locally
scripts/i18n.sh               makemessages/compilemessages inside the image
locale/ar/LC_MESSAGES/django.po|mo
web/templates/404.html 500.html
integrations/                 new app
  models.py                   StoreConnection, OrderLine, WebhookDelivery
  crypto.py                   EncryptedTextField (Fernet)
  http.py                     client(): allow-listed httpx client
  salla/oauth.py              authorize_url(), exchange_code(), refresh_if_needed()
  salla/client.py             SallaClient: list_products(), get_product(), list_orders(), get_order()
  salla/sync.py               sync_products(), sync_orders(), upsert_order()
  salla/pii.py                strip_order() -> dict without customer data
  salla/webhooks.py           verify_signature(), handle()
  services.py                 sales_summary(), realised_price(), actual_return_rate()
  views.py, urls.py           connect, callback, disconnect, sync-now, webhook
  management/commands/sync_stores.py
  tests fixtures: tests/integrations/fixtures/salla/*.json (from official doc examples, PII included on purpose)
privacy/                      new app: views.py (privacy page, export, delete), services.py (export_account, delete_account), models.py (DeletionLog)
docs/security/breach-response.md, docs/privacy/record-of-processing.md, docs/deploy.md
```

---

### Task 1: Production hardening + Docker image

**Files:**
- Modify: `config/settings.py`, `.env.example`, `.github/workflows/ci.yml`, `config/urls.py`, `web/views/calculators.py`, `pyproject.toml`, `docker-compose.yml`
- Create: `Dockerfile`, `.dockerignore`, `web/templates/404.html`, `web/templates/500.html`
- Test: `tests/test_production_settings.py`, `tests/web/test_error_pages.py`

**Interfaces:**
- Produces: env vars `ADMIN_URL` (default `"admin/"` in DEBUG; required and must not equal `"admin/"` when not DEBUG), `CSRF_TRUSTED_ORIGINS` (list), `EMAIL_URL` (django-environ `email_url`; console in DEBUG), `FIELD_ENCRYPTION_KEY` (validated here, used in Task 5), `CALCULATOR_RATE` (default `"30/m"`).
- Produces: `config/settings.py::require_admin_url(debug, path)` raises `ImproperlyConfigured`, the same pattern as `require_secret_key`.
- Produces: the Docker image runs `gunicorn config.wsgi --bind 0.0.0.0:$PORT --workers 2`; its entrypoint runs `migrate --noinput` then gunicorn.

- [ ] **Step 1: Write failing tests.** Build settings with a helper that reloads the settings module with an env dict, or unit-test pure helpers.
  - `test_secure_settings_when_not_debug`: asserts `SECURE_PROXY_SSL_HEADER == ("HTTP_X_FORWARDED_PROTO", "https")`, `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE`, `SECURE_SSL_REDIRECT`, `SECURE_HSTS_SECONDS == 31536000`, `SECURE_HSTS_INCLUDE_SUBDOMAINS`, `SECURE_CONTENT_TYPE_NOSNIFF`, `X_FRAME_OPTIONS == "DENY"`.
  - `test_require_admin_url_refuses_default_when_not_debug`.
  - `test_whitenoise_in_middleware_after_security`.
  - `test_healthz_not_redirected_to_https`: add `SECURE_REDIRECT_EXEMPT = [r"^healthz$"]` so host health checks over HTTP work.
  - `test_404_page_uses_layout`: DEBUG off, unknown URL → 404 with the site header and a link home, in both languages.
  - `test_500_template_renders_without_context`.
  - `test_public_calculator_rate_limited`: 31st POST within a minute from one IP → 429 with a friendly partial. The limit uses `CALCULATOR_RATE`, keyed on `ip`, and only applies to POST.
- [ ] **Step 2:** Run `python -m uv run pytest tests/test_production_settings.py tests/web/test_error_pages.py -q` and expect FAIL.
- [ ] **Step 3: Implement.**
  - Settings blocks that apply only when not DEBUG, plus WhiteNoise (`CompressedManifestStaticFilesStorage` via `STORAGES`) and `django-ratelimit` on `public_calculator`.
  - `ADMIN_URL` in `config/urls.py`, an `EMAIL_URL` parse and `DEFAULT_FROM_EMAIL`.
  - Dockerfile: `python:3.14-slim`; apt installs `gettext`; it builds the Tailwind CSS using `scripts/get_tailwind.py` for linux-x64 (extend that script for the platform if needed); `uv sync --locked --no-dev`; `collectstatic`; `compilemessages`; non-root user; `PORT` default 8000; a `HEALTHCHECK` on `/healthz`.
  - compose: a `web` service under `profiles: ["app"]`.
- [ ] **Step 4:** In CI, add a step that runs `manage.py check --deploy --fail-level WARNING` with `DEBUG=false`, a 50-char random `SECRET_KEY`, `ADMIN_URL=ops-7f3/`, `ALLOWED_HOSTS=example.com`, a Fernet key and `CSRF_TRUSTED_ORIGINS=https://example.com`. Also add a `docker build .` job. Run the full suite locally and expect PASS. Run `docker build -t hamish .` and `docker run` with prod-like env, then `curl /healthz` → 200.
- [ ] **Step 5: Commit** `feat: production hardening, error pages, rate limit, Docker image`.

---

### Task 2: Arabic translation, Arabic by default

**Files:**
- Create: `scripts/i18n.sh`, `locale/ar/LC_MESSAGES/django.po`, `locale/ar/LC_MESSAGES/django.mo`, `docs/i18n-glossary.md`
- Modify: `config/settings.py` (`LANGUAGE_CODE = "ar"`), templates where bidi needs `<bdi>`, `CLAUDE.md`
- Test: `tests/web/test_i18n.py`

**Interfaces:**
- Produces: `scripts/i18n.sh make|compile` runs `docker run --rm -v "$PWD:/app" -w /app hamish python manage.py makemessages -l ar --ignore=.venv --ignore=bin` / `compilemessages`.
- Produces: `docs/i18n-glossary.md`, a fixed Arabic term list used consistently:

  | English | Arabic |
  |---|---|
  | Profit | الربح |
  | Margin | هامش الربح |
  | Return on cost | العائد على التكلفة |
  | Referral fee | عمولة البيع |
  | Fulfilment fee | رسوم التوصيل والتخزين |
  | Payment fee | رسوم الدفع |
  | Landed cost | التكلفة الواصلة |
  | Estimate | تقديري |
  | at most | بحد أقصى |
  | Fees unknown | رسوم غير معروفة |
  | Cost missing | التكلفة ناقصة |
  | Thin margin | هامش ضعيف |
  | Loss | خسارة |
  | Profitable | مربح |
  | VAT-registered | مسجّل في ضريبة القيمة المضافة |
  | Listing | عرض البيع |
  | Channel | قناة البيع |
  | Target price | السعر المستهدف |

- [ ] **Step 1: Write failing tests.**
  - `test_po_has_no_untranslated_or_fuzzy_entries`: parse the `.po` with a small stdlib parser in the test; every non-header msgid has a non-empty msgstr and no `fuzzy` flag.
  - `test_po_placeholders_match`: `%(name)s` and `{{ var }}` sets are equal between msgid and msgstr.
  - `test_root_redirects_to_arabic_by_default` (no Accept-Language → `/ar/`).
  - `test_english_browser_gets_english` (`Accept-Language: en` → `/en/`).
  - `test_arabic_pages_have_no_english_ui_words`: GET `/ar/`, `/ar/calculator/`, `/ar/dashboard/`, a product page and `/ar/settings/` as a seeded user. Strip tags, digits, SKUs, product names and brand names (Amazon.sa, noon, Salla, Zid, Shopify, ZATCA, SAR), then assert no `[A-Za-z]{4,}` word remains outside an allowlist (`Hamish`, `USB`, `SSD`, `FBA`, `FBN`, `FBP`, `ASIN`, `SKU`).
  - `test_mixed_direction_amounts_wrapped`: in Arabic, every amount and percentage in the waterfall, stats and dashboard sits inside `.money` or `<bdi>`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Run `scripts/i18n.sh make`, translate every entry using the glossary (formal Modern Standard Arabic, short UI wording, the seller addressed as "you" in the singular masculine/neutral imperative used by Saudi apps), then run `scripts/i18n.sh compile`. Fix bidi spots found by the test. Set `LANGUAGE_CODE = "ar"`. Update CLAUDE.md: remove the "English until translations" note and add the i18n commands.
- [ ] **Step 4:** Run the full suite → PASS. Retake the `*-ar.png` screenshots (landing, calculator, dashboard, product detail, settings, login) and look at each one.
- [ ] **Step 5: Commit** `feat(i18n): full Arabic translation, Arabic by default`. In the report, list strings where the wording was a judgment call, so the user (a native speaker) can review them.

---

### Task 3: Plan 1 leftovers: honest verified note, cost edit/delete, faster tests

**Files:**
- Modify: `web/breakdown.py`, `partials/estimate_note.html`, `web/views/products.py`, `web/urls.py`, `partials/cost_section.html`, `tests/conftest.py`
- Test: `tests/web/test_breakdown_view.py`, `tests/web/test_products.py`

**Interfaces:**
- Produces: `web/breakdown.py::note_verified_on(breakdown) -> date | None`. It returns `breakdown.verified_on` only if at least one fee source is `"table"`; otherwise it returns None and the note reads just "Estimate".
- Produces: URLs `costs/<pk>/edit/` (`cost_edit`) and `costs/<pk>/delete/` (`cost_delete`), using the same HTMX pattern as listings (`get_owned_or_404`, the section swap, messages OOB, a non-JS fallback).

- [ ] **Step 1: Write failing tests:**
  - `test_physical_card_note_has_no_verified_date`.
  - `test_other_channel_all_seller_fees_note_has_no_verified_date`.
  - `test_table_fee_card_keeps_verified_date`.
  - `test_cost_edit_updates_profit`.
  - `test_cost_delete_falls_back_to_previous_cost`.
  - `test_cost_edit_other_account_404`.
  - `test_cost_delete_requires_post`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. Load the fee tables once per test session: a `django_db_setup` override that runs `load_fees` after migrations. Remove the per-test `load_fees` calls and keep any test that edits fee rows isolated through its transaction. Record the suite time before and after in the report.
- [ ] **Step 4:** Run the full suite → PASS. **Step 5: Commit** `fix: honest verified note, edit and delete costs, load fees once per test session`.

---

### Task 4: Fulfilment fee bands with price ranges (FBA, FBN) and noon FBP

**Files:**
- Modify: `catalog/models.py` (FulfilmentBand), `catalog/management/commands/load_fees.py`, `catalog/fees/amazon_sa.json`, `catalog/fees/noon.json`, `catalog/fees/SOURCES.md`, `catalog/services.py`, `pricing/engine.py` (band pick by price), `web/forms.py` (fulfilment choices)
- Create: a migration adding `min_price` and `max_price` to FulfilmentBand
- Test: `tests/pricing/test_engine.py`, `tests/catalog/test_fee_data.py`, `tests/catalog/test_services.py`

**Interfaces:**
- Produces: `FulfilmentBand.min_price` / `max_price` (Decimal SAR VAT-incl., nullable = open-ended). The engine dataclass `FulfilmentBand` gains the same two fields. `_pick_fulfilment` picks the smallest band that fits both size and **the listing price**, so in `target_price` the band follows each candidate price.
- Produces: fulfilment choice `"fbp"` (noon Fulfilled by Partner). It uses noon's direct-ship delivery fees when they are researched; otherwise it is "unknown" with the existing warning.

- [ ] **Step 1: Research first (no code).** From official pages only (Amazon.sa Seller Central fee pages, noon seller help center), collect the FBA and FBN fulfilment fee tables with the price split (≤ 25 SAR / > 25 SAR, or whatever the current pages say), size tiers, `source_url` and `verified_on` date. Record them in SOURCES.md with confidence labels. **If an official table can't be read, leave the band out**: fulfilment stays "unknown", exactly as it is today. Never invent or copy fee values from third-party blogs.
- [ ] **Step 2: Write failing tests:**
  - `test_band_picked_by_price_below_and_above_split` (example bands in the test, marked as example values).
  - `test_target_price_crosses_price_split`: the solver's result uses the band for its own price, so `breakdown(result)` meets the target.
  - `test_missing_band_still_unknown`.
  - `test_fbp_choice_unknown_without_data`.
  - `test_loaded_bands_have_source_and_date`.
  - Worked examples 9.24 / 113.62 / 2.24 / 126.45 are unchanged.
- [ ] **Step 3:** Run → FAIL. **Step 4:** Implement. Run the suite and `load_fees` → PASS. Update the demo seed so that FBA/FBN demo listings use the table where it now exists, and keep the honest DEMO VALUE labels elsewhere.
- [ ] **Step 5: Commit** `feat(fees): price-split fulfilment bands and noon FBP`. The report lists exactly which tables were loaded and which remain unknown.

---

### Task 5: Integrations foundation: encrypted connection, allow-listed HTTP client

**Files:**
- Create: `integrations/` (apps.py, models.py, crypto.py, http.py, admin.py, migrations), `tests/integrations/test_foundation.py`
- Modify: `config/settings.py` (INSTALLED_APPS), `pyproject.toml` (`httpx`, `cryptography`), `tests/accounts/test_scoping.py` (scan `integrations/views.py`)

**Interfaces:**
```python
# integrations/crypto.py
class EncryptedTextField(models.TextField)   # Fernet(settings.FIELD_ENCRYPTION_KEY); stores the token text, returns plaintext

# integrations/models.py
class StoreConnection(AccountOwned):
    provider: "salla"; merchant_id: CharField(64); store_name; store_domain
    access_token, refresh_token: EncryptedTextField; expires_at: DateTimeField; scopes: CharField
    prices_include_vat: BooleanField(default=True)
    status: "active" | "needs_reauth" | "disconnected"; last_sync_at, last_error: TextField(blank)
    # UniqueConstraint(account, provider); UniqueConstraint(provider, merchant_id) (one Hamish account per store)
class OrderLine(SameAccountProductMixin, AccountOwned):
    provider, external_order_id, external_item_id; product: FK Product(null=True, on_delete=SET_NULL); channel: FK Channel
    ordered_on: DateField; status: CharField; quantity: PositiveInteger; refunded_quantity: PositiveInteger(default 0)
    unit_price_ex_vat, unit_discount_ex_vat, cod_fee_share: money
    # UniqueConstraint(account, provider, external_order_id, external_item_id); NO customer fields
class WebhookDelivery(models.Model):   # not account-owned: arrives before we know the account
    provider, event, merchant_id, resource_id, received_at, status: "processed"|"ignored"|"failed", error (no payload)

# integrations/http.py
ALLOWED_HOSTS = frozenset({"api.salla.dev", "accounts.salla.sa"})
class HostNotAllowed(Exception)
def client(transport: httpx.BaseTransport | None = None) -> httpx.Client
# an event hook raises HostNotAllowed before any request to another host; https only; timeout 20 s; transport is for tests (httpx.MockTransport)
```
- [ ] **Step 1: Write failing tests:**
  - `test_tokens_encrypted_in_db` (a raw SQL read shows no plaintext).
  - `test_tokens_round_trip`.
  - `test_missing_key_when_not_debug_refuses` (via a settings helper).
  - `test_client_refuses_other_host` (`https://example.com` → HostNotAllowed, no request sent).
  - `test_client_refuses_http_scheme`.
  - `test_only_http_module_imports_httpx` (static scan of every `.py` outside `.venv`/`tests`).
  - `test_orderline_has_no_customer_fields` (model field names contain none of `customer|name|email|mobile|phone|address|city|location`, except `product`/`channel` FKs).
  - `test_connection_scoped` (another account → `for_account` excludes it).
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. Register the models in admin through `.unscoped()` with tokens excluded from forms and lists. **Step 4:** Run → PASS, and `makemigrations --check`.
- [ ] **Step 5: Commit** `feat(integrations): encrypted store connection and allow-listed HTTP client`.

---

### Task 6: Salla OAuth (Custom Mode): connect, refresh, disconnect

**Files:**
- Create: `integrations/salla/oauth.py`, `integrations/views.py`, `integrations/urls.py`, `web/templates/partials/store_connection.html`, `tests/integrations/test_salla_oauth.py`, `tests/integrations/fixtures/salla/token.json`, `user_info.json`
- Modify: `web/templates/settings.html` (a "Your stores" card), `config/urls.py`, `config/settings.py` (`SALLA_CLIENT_ID`, `SALLA_CLIENT_SECRET`, `SALLA_WEBHOOK_SECRET`, `SALLA_REDIRECT_URI`)

**Interfaces:**
```python
def authorize_url(state: str) -> str          # https://accounts.salla.sa/oauth2/auth?client_id&response_type=code&redirect_uri&scope&state
def exchange_code(code: str, http=None) -> TokenSet      # POST token URL, grant_type=authorization_code
def refresh_if_needed(connection_id: int, http=None) -> StoreConnection
#   atomic + select_for_update(); if expires_at > now + 1 day → return as is (another worker may have refreshed);
#   else POST grant_type=refresh_token; save BOTH new tokens before commit; on 400/401 → status "needs_reauth", tokens cleared
@dataclass(frozen=True) class TokenSet: access_token; refresh_token; expires_at; scope
```
URLs, all owner-only (`is_account_owner`):
- `GET integrations/salla/connect/` stores a random `state` in the session and redirects to Salla.
- `GET integrations/salla/callback/` checks `state` (one-time) and exchanges the code. It reads the merchant via `GET https://accounts.salla.sa/oauth2/user/info`, then upserts the StoreConnection. If another account already holds this merchant it refuses with a message. It then runs the first sync (Task 7/8 services; before those exist it calls a no-op stub) and redirects to settings with a message.
- `POST integrations/salla/disconnect/` deletes the tokens and sets status "disconnected". Synced products stay, become manual-editable and keep `source="salla"` for history.

- [ ] **Step 1: Write failing tests (httpx.MockTransport, fixtures from the doc examples):**
  - `test_connect_redirects_with_state_and_scopes`.
  - `test_callback_rejects_bad_or_reused_state`.
  - `test_callback_creates_connection_encrypted`.
  - `test_callback_refuses_merchant_owned_by_other_account`.
  - `test_refresh_skips_when_fresh`.
  - `test_refresh_saves_both_tokens`.
  - `test_refresh_failure_marks_needs_reauth`.
  - `test_concurrent_refresh_calls_salla_once`: two threads with `transactional_db`; the mock counts token POSTs and the count == 1.
  - `test_disconnect_clears_tokens_keeps_products`.
  - `test_connect_views_owner_only_and_login_required`.
  - `test_settings_card_states` (not connected / active with store name and last sync / needs_reauth with a reconnect button).
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement (the views stay thin, the logic lives in `oauth.py`). **Step 4:** Run → PASS. **Step 5: Commit** `feat(salla): OAuth connect, single-use refresh under lock, disconnect`.

---

### Task 7: Salla product sync + cost confirmation

**Files:**
- Create: `integrations/salla/client.py`, `integrations/salla/sync.py` (products part), `tests/integrations/test_salla_products.py`, fixtures `products_page1.json`, `products_page2.json`, `product_detail.json`, `rate_limited.json`
- Modify: `catalog/models.py` (Product `+ suggested_cost`: money null, `+ suggested_cost_currency`: CharField(3) blank), product detail template + `cost_section.html` (a "Cost from Salla: X SAR. Confirm?" banner)

**Interfaces:**
```python
class SallaClient:
    def __init__(self, connection: StoreConnection, http=None)   # calls refresh_if_needed first; Bearer header
    def list_products(self, page: int = 1) -> tuple[list[dict], int | None]   # (items, next_page)
    def get_product(self, product_id: str) -> dict
    def list_orders(self, page: int = 1, from_date: date | None = None) -> tuple[list[dict], int | None]
    def get_order(self, order_id: str) -> dict
    # GET only; on 429 sleep Retry-After (max 60 s, injectable sleeper) and retry up to 3 times; 401 → refresh once then retry
def sync_products(connection: StoreConnection, http=None) -> SyncResult   # SyncResult(created, updated, skipped)
```
Mapping, idempotent on `(account, source="salla", external_id)`:
- name → `name_ar` (and `name_en` if the store sends an English name); `sku`; `gtin` or `mpn` → `barcode`; `weight` (kg → `weight_g`).
- price → the Salla `Listing`. Use `sale_price` if it is set and lower. Store VAT-inclusive using `connection.prices_include_vat` (if off: × 1.15, rounded with q()).
- `cost_price` → `suggested_cost` (SAR). **It never creates a ProductCost by itself.** The product page shows "Salla says this costs X SAR. Use it?" → POST `products/<pk>/costs/confirm-suggested/` creates a ProductCost (purchase=X, today) and clears the suggestion. Editing the suggested value first goes through the normal cost form, pre-filled.
- Seller-edited fields (category, ads, returns, sizes) are **never overwritten** by later syncs. Only name, sku, barcode, the Salla price and the suggestion refresh.

- [ ] **Step 1: Write failing tests:**
  - `test_sync_creates_products_and_salla_listings`.
  - `test_sync_is_idempotent` (run twice → same rows).
  - `test_sync_follows_pagination`.
  - `test_sale_price_used_when_lower`.
  - `test_prices_ex_vat_store_converted`.
  - `test_cost_price_becomes_suggestion_not_cost`.
  - `test_confirm_suggested_creates_cost`.
  - `test_resync_keeps_seller_edits`.
  - `test_rate_limit_retry_after` (fake sleeper records 7).
  - `test_401_refreshes_once`.
  - `test_client_has_no_write_methods`.
  - `test_sku_clash_with_manual_product_links_instead_of_duplicating`: same SKU in the account → link that product (set source/external_id), never create a second.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS. **Step 5: Commit** `feat(salla): read-only product sync with cost suggestions`.

---

### Task 8: Salla orders → non-PII order lines → sales figures

**Files:**
- Create: `integrations/salla/pii.py`, `integrations/services.py`, `integrations/management/commands/sync_stores.py`, `tests/integrations/test_salla_orders.py`, `tests/integrations/test_no_pii.py`, fixtures `orders_page1.json`, `order_detail_full_pii.json`, `order_refunded.json`
- Modify: `integrations/salla/sync.py` (orders part), `pricing/engine.py` (`ListingInputs.returns_source: FeeSource = "seller"` → `Breakdown.fee_sources["returns"]`), `catalog/services.py` (`_engine_inputs` uses actual return rate when available)

**Interfaces:**
```python
def strip_order(order: dict) -> dict    # whitelist copy: id, date, status, items[{id, product_id, sku, quantity, price ex-tax, discount}], cod fee; nothing else
def upsert_order(connection, order: dict) -> int    # strip first; upsert OrderLine per item; unknown product → product=None (counted later after product sync); returns lines touched
def sync_orders(connection, since: date, http=None) -> SyncResult   # default since = today − 90 days
def sales_summary(account, product, channel, since: date) -> SalesSummary   # scoped aggregate over OrderLine
@dataclass(frozen=True) class SalesSummary: units: int; refunded_units: int; revenue_ex_vat: Decimal; avg_price_vat_incl: Decimal | None; orders: int
MIN_UNITS_FOR_ACTUAL_RETURN_RATE = 20       # below this the seller's own rate is used (small samples mislead)
def actual_return_rate(account, product, channel, on: date) -> Decimal | None   # last 90 days; refunded/units × 100; None if units < 20
# command: manage.py sync_stores [--account ID] → refresh + products + orders for every active connection; errors stored in last_error, never raised past one connection
```
Cancelled orders count no units. Statuses map to: completed/delivered/shipped → counted; cancelled → 0; refunded → `refunded_quantity = quantity`. Map Salla status *slugs*, taking the list from the docs, into a constant with a comment.

- [ ] **Step 1: Write failing tests:**
  - `test_strip_order_drops_every_customer_field`.
  - `test_no_pii_persisted_anywhere`: sync `order_detail_full_pii.json`, then search every text column of every table via a raw SQL information_schema loop for the fixture's name, mobile, email, city and street. Expect zero hits.
  - `test_no_pii_in_logs` (caplog at DEBUG during sync contains none of them).
  - `test_upsert_order_idempotent`.
  - `test_order_updated_to_cancelled_removes_units`.
  - `test_refund_counts_once`.
  - `test_sales_summary_scoped_and_correct` (hand-computed fixture totals in the test).
  - `test_actual_return_rate_needs_20_units`.
  - `test_breakdown_uses_actual_return_rate_with_actual_source`.
  - `test_engine_returns_source_default_seller_keeps_worked_examples` (9.24 / 2.24 unchanged).
  - `test_sync_stores_command_isolates_failures`.
  - `test_no_cross_account_aggregate` (extend the invariant-b scan: any `aggregate(`/`annotate(` in `integrations/` sits behind `for_account`).
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS. **Step 5: Commit** `feat(salla): order sync into non-PII order lines, actual return rate`.

---

### Task 9: Salla webhooks

**Files:**
- Create: `integrations/salla/webhooks.py`, `tests/integrations/test_salla_webhooks.py`, webhook fixtures (`order.created`, `order.updated`, `order.refunded`, `product.updated`, `app.uninstalled`)
- Modify: `integrations/urls.py`, `integrations/views.py`

**Interfaces:**
```python
def verify_signature(body: bytes, header: str | None, secret: str) -> bool   # hmac.compare_digest(hex HMAC-SHA256(body, secret), header)
def handle(event: str, merchant_id: str, data: dict, http=None) -> str      # "processed" | "ignored"
# POST /integrations/salla/webhook/ (csrf_exempt, no login, NOT language-prefixed): bad/missing signature → 401;
# unknown merchant → 200 "ignored"; order.* → get_order() then upsert_order(); product.* → get_product() then upsert;
# app.store.authorize → ignored in Custom Mode (logged); app.uninstalled → disconnect; exception → 500 (Salla retries)
```
- [ ] **Step 1: Write failing tests:**
  - `test_bad_signature_401_and_nothing_written`.
  - `test_unknown_merchant_ignored`.
  - `test_order_created_upserts_lines`.
  - `test_duplicate_delivery_same_result`.
  - `test_updated_before_created_ok`.
  - `test_uninstalled_disconnects`.
  - `test_failure_returns_500_and_logs_delivery_failed`.
  - `test_delivery_log_has_no_payload`.
  - `test_webhook_body_never_logged` (caplog).
  - `test_webhook_url_not_under_language_prefix`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS. **Step 5: Commit** `feat(salla): signed webhooks keep products and sales fresh`.

---

### Task 10: Real sales in the UI

**Files:**
- Modify: `web/breakdown.py`, `partials/breakdown_card.html`, `partials/profit_stats.html`, product list and detail templates, `catalog/services.py` (DashboardRow gains `sales: SalesSummary | None`), `templates/dashboard.html`, `partials/dashboard_table.html`, `web/views/settings.py` (a "Sync now" button → owner-only POST that runs `sync_stores` for this account inline, limited to 1 per 5 minutes)
- Test: `tests/web/test_sales_ui.py`

**Interfaces:**
- On a Salla listing's card, a "Real sales (last 30 days)" block shows the units sold, the average real price (VAT incl.) and "Profit at your real average price: X SAR". That profit is `listing_breakdown` at `avg_price_vat_incl`, rendered with the same "at most" rules.
- The returns line shows "actual (from store), N of M units returned" when the actual rate is used.
- Dashboard: an optional "Sold (30 days)" column, shown only when the account has a connection. Salla-synced products carry a small "Salla" tag, and the products list can be filtered by source.

- [ ] **Step 1: Write failing tests:**
  - `test_real_sales_block_only_for_salla_listings_with_sales`.
  - `test_profit_at_real_price_matches_engine`.
  - `test_actual_return_label`.
  - `test_dashboard_sold_column_only_when_connected`.
  - `test_sync_now_owner_only_and_throttled`.
  - `test_other_account_sales_never_shown`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement (use the frontend-design tokens and translate every new string into Arabic). **Step 4:** Run → PASS, and take screenshots in Arabic and English. **Step 5: Commit** `feat(web): real Salla sales on cards and dashboard`.

---

### Task 11: PDPL: privacy page, data export, account deletion, documents

**Files:**
- Create: `privacy/` (apps, models `DeletionLog`, services, views, urls, templates `privacy.html`, `export_confirm`, `delete_confirm`), `docs/security/breach-response.md`, `docs/privacy/record-of-processing.md`, `tests/privacy/test_export.py`, `test_delete.py`, `test_pages.py`
- Modify: the footer (privacy link), the signup page (a one-line notice linking the privacy page), the settings page ("Your data" card)

**Interfaces:**
```python
def export_account(account) -> bytes      # ZIP: account.json + one JSON file per account-owned model (all rows via for_account), README.txt; no tokens, no password hash
def delete_account(account, user) -> None # atomic: revoke store tokens (best effort POST to Salla revoke if documented, else just delete), delete every account-owned row,
                                          # the Account, memberships, users, allauth email addresses and sessions; write DeletionLog(deleted_at, reason="user_request", counts JSON) with NO ids, emails or names
class DeletionLog(models.Model): deleted_at; counts: JSONField
```
- Pages: `privacy/` (public, AR/EN) describes the data inventory in plain words, following spec §10. The page is marked "draft — pending legal review".
- `settings/data/export/` (owner, POST → download `hamish-export-YYYY-MM-DD.zip`).
- `settings/data/delete/` (owner; the confirmation requires typing the account email and the password; POST → delete → log out → landing with a message).

- [ ] **Step 1: Write failing tests:**
  - `test_export_contains_every_account_owned_model`: iterate `apps.get_models()` for AccountOwned subclasses; each has a file with the right row count.
  - `test_export_excludes_tokens_and_password`.
  - `test_export_only_own_account`.
  - `test_delete_leaves_no_rows_for_account` (every AccountOwned model count == 0 for that account id; other accounts untouched).
  - `test_delete_requires_email_and_password`.
  - `test_deletion_log_has_no_personal_data`.
  - `test_privacy_page_public_both_languages`.
  - `test_signup_links_privacy`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. Write the two docs:
  - Breach response: detect → contain → assess within 24 h → notify SDAIA within 72 h if harm is likely → notify users → post-mortem, with owner and contact placeholders.
  - Record of processing: the table from spec §10, with purposes, retention, recipients (host, email provider) and transfers.
- [ ] **Step 4:** Run → PASS. **Step 5: Commit** `feat(privacy): privacy page, data export, account deletion, PDPL documents`.

---

### Task 12: Demo story for Salla + docs refresh

**Files:**
- Modify: `catalog/management/commands/seed_demo.py` (the electronics demo gets a `StoreConnection` with status "active", dummy encrypted tokens marked DEMO and no real merchant, plus about 90 days of generated non-PII `OrderLine` rows with a few refunds, so the "Real sales" block and the actual return rate show), `README.md` (Salla setup, PDPL, deploy, Arabic default, new screenshots), `CLAUDE.md` (Key Paths for `integrations/` and `privacy/`, new env vars, new commands)
- Test: `tests/catalog/test_seed_demo.py`

- [ ] **Step 1: Write failing tests:**
  - `test_demo_has_salla_connection_and_sales`.
  - `test_demo_sync_command_skips_demo_connection` (never calls the network).
  - `test_demo_actual_return_rate_shown_for_one_product`.
  - The Plan 1 status mix is unchanged or updated with the new counts asserted.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS, then retake the README screenshots in AR and EN. **Step 5: Commit** `feat(demo): Salla-connected demo seller, docs refresh`.

---

### Task 13: Deploy runbook, migration squash, final checks

**Files:**
- Create: `docs/deploy.md`, `.env.production.example`
- Modify: migrations (squash per app before the first deploy; remove the originals only after `migrate` from an empty DB and the full suite pass), `README.md`, `CLAUDE.md` (Pending)

- [ ] **Step 1: Choose the free host.** Research the current free tiers on official pricing pages only (a container web service plus managed Postgres, for example Render, Koyeb, Fly.io, Neon or Supabase). Record the comparison and the pick with sources and dates in `docs/deploy.md`.
  - Criteria: runs the Dockerfile; free Postgres that doesn't expire; HTTPS on a subdomain; env vars; a free scheduled job or an external cron ping for `sync_stores`.
  - Also pick a free transactional email provider (SMTP via `EMAIL_URL`).
- [ ] **Step 2:** Squash the migrations, then run `migrate` on an empty DB, the full suite and `makemigrations --check`.
- [ ] **Step 3:** Write `docs/deploy.md`, step by step for the user: accounts to create (**the user creates them**; Claude never enters passwords or payment details), env vars, first deploy, `load_fees`, creating the admin user, the Salla app redirect and webhook URLs, the `sync_stores` schedule, backups, and a rollback.
- [ ] **Step 4: Final checks.**
  - `docker build`; run the image with prod-like env; the `check --deploy` CI job is green.
  - A browser walk in Arabic: signup, product, listings, dashboard, settings, export, delete account.
  - **With the user's Salla app** (if verified by then): connect the demo store, sync, check that products, cost suggestions, sales and a webhook arrive, then disconnect.
- [ ] **Step 5: Commit** `chore: squash migrations, deploy runbook`. The deploy itself happens with the user, following `docs/deploy.md`.

---

## Self-review notes
- **Spec coverage:**

  | Spec section | Covered by |
  |---|---|
  | §4 Salla read-only | Tasks 5–10 |
  | §4 cost_price pre-fill with confirmation | Task 7 |
  | §4 actual return rate | Task 8 |
  | §4/§10 PDPL | Task 11 |
  | §4 AR/EN | Task 2 |
  | §7 StoreConnection with lock | Tasks 5–6 |
  | §7 SalesAggregate | Task 8 (computed; ruling 2) |
  | §7 ActualFeeSummary | ruling 1 |
  | §8b, §8c | Tasks 5, 8 |
  | §12 stack additions | Tasks 1, 5 |
  | §15 verification items | Tasks 5, 8, 11, 13 |
  | Plan 1 parked items | Tasks 1, 3, 4, 13 |

- **Not covered on purpose:** CSV/Excel import and AI invoices (stretch, separate plan); Salla Easy Mode (only needed if the app is published publicly; Custom Mode for now); SP-API (Project 2).
