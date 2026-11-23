# Hamish (هامش)

## Approach
A multi-seller web platform for the Saudi e-commerce market that shows each seller their **true profit per product
per sales channel** (Amazon.sa, Noon, Salla/Zid/Shopify, physical shops). It will grow into competitor price
tracking, price recommendations and auto-repricing. It also serves beginners (free public calculator) and, later,
suppliers. The current goal is **Project 1: Profit & Pricing Core**, a polished, production-ready demo and portfolio
piece for AI & Automation roles, built over about 12 weeks. The user wants everything perfect: design, backend and frontend.

## Stack & Key Commands
- Language / framework: Python 3.14 (`.python-version`; dev and CI both use it), Django 5.2 LTS, HTMX, Tailwind (standalone CLI), PostgreSQL, Docker Compose
- Install: `python -m pip install --user uv` (once), then `python -m uv sync` (uv uses Python 3.14 from `.python-version`); run uv as `python -m uv ...` if `uv` is not on PATH
- Run/dev: `docker compose up -d db`, `uv run python manage.py migrate`, `uv run python manage.py runserver 0.0.0.0:8000` (bind all interfaces; the default 127.0.0.1 fails in browsers that try IPv6). Needs a `.env` with `DEBUG=true` (copy `.env.example`) or a real `SECRET_KEY`: with DEBUG off, `config/settings.py::require_secret_key` refuses a missing/placeholder key (tests get a test key from `config/settings_test.py`; CI sets one)
- `DATABASE_URL` must use `127.0.0.1`, never `localhost`: on this PC `localhost` tries IPv6 first and each Postgres connect hangs ~130 s (Django opens one per request), which made every DB page and login take minutes (fixed 2026-11-23 in `.env` + `.env.example`; CI on Linux is unaffected)
- Python 3.14 is pinned because on this PC Windows Application Control blocks psycopg-binary's DLL in a 3.13 venv; keep dev and CI on the same version
- Fees: `uv run python manage.py load_fees` loads `catalog/fees/*.json` (idempotent; sources in `catalog/fees/SOURCES.md`; re-run after editing the JSON)
- Demo data: `uv run python manage.py seed_demo [--reset]` (runs load_fees first; demo-electronics@ / demo-home@hamish.local; password from env `DEMO_PASSWORD`, default `demo12345` only when DEBUG; DEBUG off needs `--force` + DEMO_PASSWORD; refuses if a demo email belongs to a non-"Demo:" account; `--reset` wipes only the two demo accounts; statuses come from the real engine, tested in `tests/catalog/test_seed_demo.py`)
- Test: `uv run pytest -v` (needs the docker db up); lint: `uv run ruff check .`
- CSS: `python scripts/get_tailwind.py` (once, pinned Tailwind v4.3.3 into gitignored `bin/`), then `bin/tailwindcss -i web/static/src/input.css -o web/static/dist/app.css --minify` (`--watch` while editing); `dist/` is gitignored and tests never need it
- i18n: `scripts/i18n.sh make` (extract strings via Docker) / `scripts/i18n.sh compile` (compile .mo); on Windows without gettext, compile with `python scratchpad/compile_po.py locale/ar/LC_MESSAGES/django.po locale/ar/LC_MESSAGES/django.mo`; glossary in `docs/i18n-glossary.md`; `LANGUAGE_CODE = "ar"` (Arabic default); template strings with literal `%` must be `%%` in the .po file (Django doubles `%` at both extraction and runtime)
- Build: `Dockerfile` + `scripts/docker-entrypoint.sh`; CI is `.github/workflows/ci.yml`; nightly sync: `.github/workflows/sync-stores.yml`

## Key Paths
- Design spec (source of truth): `docs/superpowers/specs/2026-11-21-profit-core-design.md`
- Overview PDF for the user: `docs/Hamish-Project-Overview.pdf` (also on the Desktop)
- Design system: tokens + components in `web/static/src/input.css`; partials in `web/templates/partials/` (amount, badge, source_tag, waterfall_row, field, estimate_note, icon); form widgets via `{% field_widget %}` (`web/templatetags/formfields.py`); live gallery at `/en/_styleguide/` (DEBUG only); screenshots in `docs/screenshots/`
- Products/costs/listings: `web/forms.py` (MoneyField parses Arabic digits; `clean_fx_rate` shared by cost form + calculator), `web/views/products.py` (HTMX pattern documented in its docstring), `web/urls.py`; product page partials `partials/{cost_section,cost_form,listing_section,listing_row,listing_form}.html`
- Profit card: `web/breakdown.py` (Breakdown -> waterfall rows, status, warning texts; no DB), `partials/breakdown_card.html` built from the shared `partials/waterfall.html` + `split_bar.html` (also used by the landing hero); target calculator `web/views/calculators.py` (`POST listings/<pk>/target/`, POST-only) + `partials/target_{calc,result}.html`; cards are computed in `products.listings_context()` (fees resolved once per listing, ~5 queries each)
- Dashboard: `catalog/services.py` (`all_dashboard_rows` resolves each listing once, `filter_and_sort`, `dashboard_rows`, `dashboard_summary`: average margin excludes "at most" rows), `web/views/dashboard.py` (GET ?channel=&status=&sort=, htmx swaps `partials/dashboard_table.html`, push-url), `templates/dashboard.html`; status = `pricing.status.profit_status` (same as cards); `Product.cost_on` uses prefetched `costs` when present (the prefetch must hold ALL costs); GET views that branch on HX-Request wrap responses in `vary_on_htmx()` (`web/views/htmx.py`)
- Public calculator: `web/views/calculators.py` (`PublicCalculatorView`, `calculate()`: resolve_fees(account=None) + engine, saves nothing), `web/forms.py::PublicCalculatorForm` (hidden `category_channel` resets the category when the channel changes; the live post then sends `partials/calc_channel_fields.html` out of band), `templates/calculator.html` + `partials/calc_result.html`; presentation via `web/breakdown.py::breakdown_context` (no Listing/Account; `card_context` wraps it) and `partials/profit_stats.html` (shared with cards); live target uses `target_result.html` with `live=True` (no autofocus); live responses also swap `partials/calc_summary.html` (phone profit bar) and `partials/calc_status.html` (persistent aria-live) out of band; `FeeRule.category_default_used` → warning "category_default_used" when a requested category falls back to the channel default row (noon FBN/FBP-only categories with self-ship)
- Settings + fee overrides: `web/views/settings.py` (`settings/`, `settings/overrides/new/` with `?channel=` category swap via hx-select, `settings/overrides/<pk>/delete/`; owner-only via `accounts.mixins.is_account_owner`), `web/forms.py::AccountSettingsForm` / `FeeOverrideForm` (percent typed, fraction stored), `templates/settings.html` + `partials/override_{section,row,form}.html`; profit cards link unknown rates to `settings#fee-overrides` and unknown fulfilment to the listing edit form (`web/breakdown.py::card_hint_links`); overrides fall back per field (category → "All categories" → table); completeness is DECLARED: `FeeSchedule.gaps` (from the fee JSON, see `catalog/fees/SOURCES.md`) are unknown until covered, and an incomplete row completes only when the seller covers every gap; `web/links.py::fee_overrides_url`
- Profit engine: `pricing/engine.py` (pure Python, no Django; `target_price` = bisection + a 20-halala downward scan, because per-line rounding makes profit only almost monotonic)
- Shared view helpers: `web/views/htmx.py` (`is_htmx`, `vary_on_htmx`, `section_response`), `web/views/common.py` (`save_or_duplicate_error`, `category_labels`); cost parts + fx rate -> CostInputs via `catalog/services.py::cost_inputs_in_sar`
- i18n: `locale/ar/LC_MESSAGES/django.po` (source translations), `locale/ar/LC_MESSAGES/django.mo` (compiled); `docs/i18n-glossary.md` (fixed Arabic terms); `scripts/i18n.sh` (Docker-based makemessages/compilemessages); `config/settings.py` has `LANGUAGE_CODE = "ar"`, `LANGUAGES`, `LOCALE_PATHS`; `tests/web/test_i18n.py` (6 tests: .po completeness, placeholders, redirect, English override, Arabic pages no English words, bidi amounts)
- Plans: `docs/superpowers/plans/` (Plan 1 done; Plan 2 = `2026-11-21-plan2-salla-pdpl-arabic-deploy.md`, 13 tasks, weeks 8–12, adds `integrations/` + `privacy/` apps)
- Salla integration: `integrations/` (`models.py` StoreConnection with encrypted tokens, non-PII OrderLine, payload-free WebhookDelivery; `salla/{oauth,client,sync,webhooks,pii}.py`; `services.py` = sales summary + `actual_return_rate`, needs >= 20 units in 90 days; `views.py` connect/callback/disconnect + signed webhook; `management/commands/sync_stores.py`); real-sales block: `web/views/products.py::real_sales_context`; "Sync now": `web/views/settings.py`
- Demo Salla store: `seed_demo` gives the electronics seller a StoreConnection with merchant id `DEMO-0000` (`DEMO_MERCHANT_PREFIX`, `StoreConnection.is_demo`) and generated order lines (`DEMO_SALES`); `sync_stores` excludes it and `sync_store` returns early for it, so it never touches the network
- Privacy / PDPL: `privacy/` (`services.py` export ZIP without tokens + `delete_account` with anonymous DeletionLog, views at `/privacy/`); docs in `docs/privacy/record-of-processing.md`, `docs/security/breach-response.md`
- Env vars (`.env.example`): `SALLA_CLIENT_ID`, `SALLA_CLIENT_SECRET`, `SALLA_WEBHOOK_SECRET`, `SALLA_REDIRECT_URI` (must match the Partners portal callback exactly), `FIELD_ENCRYPTION_KEY` (Fernet key for stored tokens), plus production-only `ADMIN_URL`, `CSRF_TRUSTED_ORIGINS`, `EMAIL_URL`, `CALCULATOR_RATE`
- Commands: `uv run python manage.py sync_stores [--account ID]` (refresh every active Salla connection; schedule nightly); deploy via `Dockerfile` + `scripts/docker-entrypoint.sh`, health check `/healthz`
- Planned: `ai/` (swappable AI provider)

## Conventions
- All account-scoped queries go through a scoped manager (`for_account(...)`); never raw `.objects` in views.
- Money uses `Decimal`, rounded to halalas; the engine always works in SAR.
- Fee values must have a source URL and a verified date. Never invent fee numbers.
- UI: logical CSS only (ms-/me-/ps-/pe-, start/end, *-inline-*); wrap amounts in an INLINE `<span class="money">` (never on a td/flex item: its `direction: ltr` flips alignment); show amounts with `partials/amount.html` (uses the `money` filter); status always colour + icon + word; every string in `{% translate %}`
- Forms never take account/product from POST: views build the instance with `account=request.account` first; forms that read owned data take `account=`. ModelForm skips constraints that involve `account` (not a form field), so per-account uniqueness is checked in the form (e.g. `clean_sku`).
- HTMX: errors return 200 + the form partial (swaps itself); success returns the section with HX-Retarget/HX-Reswap and messages out-of-band into `#messages`.
- Honest figures: fee sources are actual/seller/table/none (self-ship fulfilment and every physical-shop fee: "Not charged", set in `resolve_fees`)/unknown, plus the page-only "illustrative" (landing example: made-up fees, no verified date); the "other" channel has no fee table (`other.json` declares all gaps); any result with an unknown fee or missing cost shows profit/margin/ROI as "at most" (muted, no split bar) and a "Cost missing"/"Fees unknown" badge, never a green badge. Dashboard/calculator must follow this: status from `pricing/status.py::profit_status` (pure, shared by cards and dashboard), colours/"at most" helpers (`tone_class`, `card_context`) in `web/breakdown.py`.
- Plain, conventional, well-commented code: the user must be able to explain it in interviews (knows Java, learning Python).
- Free tiers only for now; switching to paid must be config-only.

## Decisions
- 2026-11-21: Django + HTMX + PostgreSQL chosen over FastAPI because the user requires smooth production deployment.
- 2026-11-21: Profit is per sale only in P1 (no monthly overheads).
- 2026-11-21: Gemini free tier for demo data only; real seller invoices need a paid, no-training provider.
- 2026-11-21: Cut order if late: AI invoice reading first, then bulk import.
- 2026-11-21 (design v2, APPROVED by the user; build method: subagent-driven): read-only Salla connection in P1 (SP-API needs a company + real seller account → Project 2);
  ads/returns per unit in the engine; fee source actual → seller → table → unknown; invariants: isolation, no pooling, official sources only;
  never persist end-customer PII from orders. Research + sources: `docs/research/2026-11-21-integrations-and-compliance.md`.
- 2026-11-21: Plan 1 merged into `main` (e5e20f9, 533 tests); feature branches merge locally into `main`. No git remote yet: add a GitHub remote before any push.
- 2026-11-21: Python pinned to 3.14 for dev AND CI (not 3.13): Windows Application Control on this PC blocks psycopg-binary's DLL under 3.13.
- 2026-11-21: Parked to Plan 2: FBA/FBN fulfilment bands (25 SAR price split), noon FBP as its own choice, "fees verified on" note for physical/"other" cards with no table fee, Arabic translations + default language "ar".
- 2026-11-22: Plan 2 executed and merged into main (a5caa87, 665 tests). 13 tasks, 17 commits. All 5 rulings approved: Salla COD fee = info only; non-PII OrderLine rows; per-connection prices_include_vat (default on); inline webhooks + payload-free delivery log; Arabic default. Hosting pick: Render + Neon + Resend. Deploy runbook in `docs/deploy.md`.
- 2026-11-22: Deploy deferred — build impressive features first, deploy the polished version once. Deploy anytime in 30 min via `docs/deploy.md`.
- 2026-11-23: Next feature = AI competitor search (Gemini API; key goes in `.env`, never committed). Goal: useful to both brand-new and established Saudi sellers. Design (draft, awaiting approval): `docs/superpowers/specs/2026-11-23-market-check-design.md` — approach A (Gemini + Google Search grounding), seller confirms matches, verdict vs cheapest confirmed price, built on a fake provider first; if free Gemini search fails, keep the fake provider (no approach B).

## Pending
- [x] Write the Project 1 implementation plan (superpowers:writing-plans)
- [x] Research real Amazon.sa / Noon / Salla / Zid / Shopify fees with sources
- [x] Plan 1 final review (whole branch feat/plan1; fix wave 120bc1f + 42a5591)
- [x] Browser end-to-end walk (sign up → product → listings → breakdown → target → dashboard → settings → calculator → Arabic/RTL)
- [x] Plan 2 deploy checklist: `SECURE_PROXY_SSL_HEADER` (behind the host's proxy); `SESSION_COOKIE_SECURE` and `CSRF_COOKIE_SECURE`; HSTS (`SECURE_HSTS_SECONDS`) and `SECURE_SSL_REDIRECT` when not DEBUG; `CSRF_TRUSTED_ORIGINS` for the real domain; a real email backend (email verification is mandatory when DEBUG is off); 404 and 500 templates; static file serving (WhiteNoise); rate limiting on the public calculator; a non-default admin path (not `/admin/`); `manage.py check --deploy` in CI; squash the migrations before the first deploy; load the fee tables once per test session (faster tests); editing and deleting a saved cost
- [x] Write Plan 2 (Arabic translations, Salla connection, PDPL, deploy + checklist above, parked items in Decisions)
- [x] Plan 2 Task 13: migrations squashed (one 0001_initial per app; catalog seed_channels ported into it), `docs/deploy.md` runbook (Render + Neon + Resend + GitHub Actions `sync-stores.yml`), `.env.production.example`
- [x] Plan 2 executed (13 tasks, 665 tests) and merged into main (a5caa87)
- [ ] USER: follow `docs/deploy.md` (accounts, push to GitHub, first deploy, `load_fees`, createsuperuser); browser walk + Salla app test still to do
- [ ] USER: register as a Salla Partner + ID verification (blocks the Salla connection)
- [ ] Plan 3 (Market check) written: `docs/superpowers/plans/2026-11-23-plan3-market-check.md` (11 tasks, branch `feat/plan3-market-check`); awaiting the user's review + execution choice
- [ ] USER: create a Gemini API key (aistudio.google.com → Get API key), put it in `.env` as `GEMINI_API_KEY` (never in chat/git); then Plan 3 Task 10 Step 7 (live spike)
