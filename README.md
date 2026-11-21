# Hamish (هامش)

Hamish shows Saudi online sellers their **true profit per product, per sales channel**:
Amazon.sa, noon, Salla, Zid, Shopify and a physical shop. It is Arabic-first (RTL) and
multi-seller, built with Django + HTMX + PostgreSQL.

For every listing it takes the shelf price (VAT included), takes away the marketplace
fees, VAT, the landed cost (in USD, CNY or SAR), the seller's own shipping, ads and
expected returns, and shows what is really left per sale.

## Setup from a clean clone
You need Python, Docker (for PostgreSQL) and Git. On Windows, run these in Git Bash.

```
python -m pip install --user uv       # once; then use `uv` (or `python -m uv` if uv is not on PATH)
cp .env.example .env                  # local settings: DEBUG=true, the dev database URL
docker compose up -d db               # PostgreSQL 17 on localhost:5432
uv sync                               # installs Python 3.13 (.python-version) and the dependencies into .venv
uv run python manage.py migrate
uv run python manage.py load_fees     # the researched fee tables (idempotent)
uv run python manage.py seed_demo     # the two demo sellers (idempotent; also runs load_fees)
python scripts/get_tailwind.py        # once: the pinned Tailwind CLI (v4.3.3) into bin/, sha256-checked
bin/tailwindcss -i web/static/src/input.css -o web/static/dist/app.css --minify
uv run python manage.py runserver
```
Then open http://127.0.0.1:8000/ (English at `/en/`, Arabic at `/ar/`).

- On Windows the Tailwind binary is `bin/tailwindcss.exe`. Use `--watch` instead of
  `--minify` while editing templates or `web/static/src/input.css`. The built CSS
  (`web/static/dist/`) is gitignored; tests do not need it.
- `.env` sets `DEBUG=true`. Without it, `DEBUG` is off: the app refuses to start unless
  `SECRET_KEY` is a real secret (not the dev default or `change-me`), `runserver` does
  not serve the CSS, sign-up needs email verification, and `seed_demo` needs both
  `--force` and `DEMO_PASSWORD` (below).
- `seed_demo --reset` deletes the two demo sellers' products, costs, listings and fee
  overrides and creates them again. It never touches any other account.
- HTMX is vendored at `web/static/vendor/htmx.min.js`: htmx 2.0.11, downloaded from
  https://cdn.jsdelivr.net/npm/htmx.org@2.0.11/dist/htmx.min.js

## Tests and lint
The tests need the database container running (`docker compose up -d db`).
```
uv run pytest                                          # the full suite (-v for names)
uv run ruff check .                                    # lint
uv run python manage.py makemigrations --check --dry-run
```
CI (`.github/workflows/ci.yml`) runs the same three on every push.

## Demo logins
| Email | Seller |
|---|---|
| `demo-electronics@hamish.local` | Electronics accessories importer, VAT-registered. Amazon.sa, noon and a Salla store; costs in USD and CNY. |
| `demo-home@hamish.local` | Home goods, not VAT-registered. Salla, Zid, noon and a physical shop. |

Password: the value of the `DEMO_PASSWORD` environment variable when you ran `seed_demo`.
If it is not set, the password is `demo12345`, but only when `DEBUG` is on. With `DEBUG`
off, `seed_demo` runs only with `--force` and a `DEMO_PASSWORD`; otherwise it stops with an
error. It also refuses, changing nothing, if a demo email already belongs to a real
(non-demo) account.

Each demo seller has 9 or 10 products. Their dashboards show, computed by the real
engine (not forced): listings that lose money (e.g. a cheap cable on Amazon FBA, a power
bank on noon after the supplier raised the price), thin margins (a big-ticket SSD on a
low commission), profitable ones, a noon FBN listing with "Fees unknown" (the seller has
not entered noon's fulfilment fee) and a new product with "Cost missing". Prices and
costs are illustrative. Fee tables come only from the official sources in
`catalog/fees`. The demo sellers' own entries (gateway rates, fulfilment fees per
listing) are illustrative demo values, marked as such in
`catalog/management/commands/seed_demo.py`.

## Feature tour
1. **Dashboard** (`/en/dashboard/`): every listing with profit, margin and a status
   (Loss, Thin margin, Profitable, Fees unknown, Cost missing), worst margin first.
   Filter by channel and status, sort by margin, profit or name.
2. **Products**: costs in any currency with an exchange rate, cost history (a new
   supplier price is a new row), and one listing per channel.
3. **Profit breakdown** on each listing: a waterfall from the shelf price to profit, with
   the source of every fee (real fees, the seller's own rate, our fee table, unknown).
4. **Target price**: the lowest price that reaches a target margin or profit per sale.
5. **Settings**: VAT registration, the target and "thin" margins, and the seller's own fee
   rates (e.g. their payment-gateway rate), which replace unknown table values.
6. **Free calculator** (`/en/calculator/`): the same engine for anyone, no login,
   nothing saved.
7. **Arabic and English**: every page in both, right-to-left in Arabic.

## Screenshots
| | |
|---|---|
| ![Electronics seller dashboard](docs/screenshots/demo-electronics-dashboard-en.png) | ![The same dashboard in Arabic](docs/screenshots/demo-electronics-dashboard-ar.png) |
| Electronics seller: 3 losses, 4 thin margins, unknowns kept out of the average | The same page in Arabic (RTL) |
| ![Home goods seller dashboard](docs/screenshots/demo-home-dashboard-en.png) | ![Profit breakdown](docs/screenshots/breakdown-en.png) |
| Home goods seller (not VAT-registered) | A listing's profit breakdown, with fee sources |
| ![Product detail](docs/screenshots/products-detail-en.png) | ![Settings and fee overrides](docs/screenshots/settings-en.png) |
| Product: costs in USD, listings per channel | Settings: VAT and the seller's own fee rates |
| ![Free calculator](docs/screenshots/calculator-en.png) | ![Landing page](docs/screenshots/landing-en.png) |
| The public calculator | The landing page |

More screens are in `docs/screenshots/`.

## Honesty principles
- **Every fee has a source.** Fee tables come only from the channels' official pages,
  each with its URL and the date we verified it (`catalog/fees/*.json`, explained in
  `catalog/fees/SOURCES.md`). We never invent a fee. A fee we could not confirm is
  stored as unknown, not as a guess.
- **Where each number comes from is shown**: the seller's real fees, their own rate,
  our fee table, "not charged", or unknown.
- **"At most"**: when a fee is unknown or the product cost is missing, the real profit
  can only be lower, so profit and margin are shown as "at most" with a "Fees unknown"
  or "Cost missing" badge, never a green "Profitable". Such rows are left out of the
  dashboard's average margin, and the page says how many.
- **Estimates, not advice**: the numbers are per sale, from the seller's own inputs and
  published fee tables. Check important numbers against your own statements.

## Known limitations / before production
- **Arabic translations are pending (Plan 2).** Arabic pages are fully RTL and product
  and channel names are Arabic, but most interface text is still English.
- **Amazon FBA and noon FBN fulfilment fees are not loaded.** Their published tables
  have two prices per size band (by selling price), which our band table cannot hold
  yet. Until then, a marketplace-fulfilled listing needs the seller's own fulfilment fee,
  or it shows "Fees unknown".
- **noon FBP direct-ship fees are not loaded** (charged per shipment, not per unit).
- **Some categories have no confirmed referral rate** (price-tiered or contradictory
  pages): those stay unknown until the seller enters their own rate.
- **The "Other" channel has no fee table**: its fees show as unknown until the seller
  enters their own rates in Settings.
- Profit is per sale only: no monthly overheads (rent, salaries, subscriptions).
- No marketplace connections yet: fees and costs are entered by hand (a read-only Salla
  connection is planned).

**Before the first production deploy (Plan 2 checklist):**
- `SECURE_PROXY_SSL_HEADER` (behind the host's proxy)
- `SESSION_COOKIE_SECURE` and `CSRF_COOKIE_SECURE`
- HSTS (`SECURE_HSTS_SECONDS`) and `SECURE_SSL_REDIRECT` when not DEBUG
- `CSRF_TRUSTED_ORIGINS` for the real domain
- a real email backend (email verification is mandatory when DEBUG is off)
- 404 and 500 templates
- static file serving (WhiteNoise)
- rate limiting on the public calculator
- a non-default admin path (not `/admin/`)
- `manage.py check --deploy` in CI
- squash the migrations before the first deploy
- load the fee tables once per test session (faster tests)
- editing and deleting a saved cost
