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
uv sync                               # installs Python 3.14 (.python-version) and the dependencies into .venv
uv run python manage.py migrate
uv run python manage.py load_fees     # the researched fee tables (idempotent)
uv run python manage.py seed_demo     # the two demo sellers (idempotent; also runs load_fees)
python scripts/get_tailwind.py        # once: the pinned Tailwind CLI (v4.3.3) into bin/, sha256-checked
bin/tailwindcss -i web/static/src/input.css -o web/static/dist/app.css --minify
uv run python manage.py runserver
```
Then open http://127.0.0.1:8000/ (Arabic is the default language: `/` redirects to `/ar/`;
English is at `/en/`).

- On Windows the Tailwind binary is `bin/tailwindcss.exe`. Use `--watch` instead of
  `--minify` while editing templates or `web/static/src/input.css`. The built CSS
  (`web/static/dist/`) is gitignored; tests do not need it.
- `.env` sets `DEBUG=true`. Without it, `DEBUG` is off: the app refuses to start unless
  `SECRET_KEY` is a real secret (not the dev default or `change-me`), `runserver` does
  not serve the CSS, sign-up needs email verification, and `seed_demo` needs both
  `--force` and `DEMO_PASSWORD` (below).
- `seed_demo --reset` deletes the two demo sellers' products, costs, listings, fee
  overrides, the Salla connection and its order lines, and creates them again. It never touches any other account.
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
| `demo-electronics@hamish.local` | Electronics accessories importer, VAT-registered. Amazon.sa, noon and a Salla store; costs in USD and CNY. Has a make-believe Salla connection with 90 days of generated sales. |
| `demo-home@hamish.local` | Home goods, not VAT-registered. Salla, Zid, noon and a physical shop. |

Password: the value of the `DEMO_PASSWORD` environment variable when you ran `seed_demo`.
If it is not set, the password is `demo12345`, but only when `DEBUG` is on. With `DEBUG`
off, `seed_demo` runs only with `--force` and a `DEMO_PASSWORD`; otherwise it stops with an
error. It also refuses, changing nothing, if a demo email already belongs to a real
(non-demo) account.

The electronics seller's Salla connection is a demo: its merchant id is `DEMO-0000`, the
tokens are fake, and `sync_stores` and the "Sync now" button skip it, so it never calls
Salla. Its 90 days of order lines are generated (no customer data), so the charger and
the power bank show a "Real sales" block and a measured return rate (at least 20 units
in 90 days are needed; the earbuds sell fewer and keep the seller's own rate).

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
7. **Arabic and English**: every page in both, right-to-left in Arabic. Arabic is the
   default; the fixed Arabic terms are in `docs/i18n-glossary.md`.
8. **Salla connection** (Settings): a read-only link to the seller's Salla store. Products
   and orders are imported, cards show "Real sales" (last 30 days) and the measured
   return rate replaces the seller's estimate once there are enough sales.
9. **Privacy** (`/en/privacy/`): the privacy notice, a ZIP export of all the seller's
   data and permanent account deletion (PDPL rights of access and erasure).

## Salla connection
Hamish reads a seller's Salla store with a read-only OAuth app ("Custom Mode") from the
Salla Partners portal. Nothing is written back to the store.

1. Register as a Salla Partner and create the app. Register these URLs in the portal:
   the callback `https://<your-domain>/en/integrations/salla/callback/` and the webhook
   `https://<your-domain>/integrations/salla/webhook/`.
2. Set the environment variables (see `.env.example`): `SALLA_CLIENT_ID`,
   `SALLA_CLIENT_SECRET`, `SALLA_WEBHOOK_SECRET`, `SALLA_REDIRECT_URI` (must equal the
   registered callback exactly) and `FIELD_ENCRYPTION_KEY` (encrypts the stored tokens;
   generate your own).
3. The seller connects from Settings. Products and orders are imported at once; webhooks
   keep them fresh and `manage.py sync_stores [--account ID]` refreshes every active
   connection (run it nightly from a scheduler).

What is stored: order lines only (product, quantity, price, refunds), never the end
customer's name, phone, address or email (a test scans the model fields for this).

## Privacy and PDPL
- Data export and account deletion are self-service on the privacy page. The export
  never contains passwords or store tokens. Deletion removes the account's rows in one
  transaction and keeps only an anonymous log.
- Tokens are encrypted at rest. Webhook deliveries are logged without their payload.
- The record of processing is `docs/privacy/record-of-processing.md`; the breach
  response plan is `docs/security/breach-response.md`.

## Deploy
The `Dockerfile` builds the CSS, collects static files (WhiteNoise) and compiles the
Arabic translations; `scripts/docker-entrypoint.sh` migrates and starts gunicorn on
`$PORT`; `/healthz` is the health check. With `DEBUG` off the app needs: a real
`SECRET_KEY`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, a non-default `ADMIN_URL`,
`FIELD_ENCRYPTION_KEY`, `DATABASE_URL` and an `EMAIL_URL` (see `.env.example`). Then run
`manage.py load_fees` once. The step-by-step runbook (Render + Neon + Resend, Salla URLs,
nightly sync, backups, rollback) is `docs/deploy.md`; the variables are in
`.env.production.example`. CI runs `manage.py check --deploy` and a Docker build.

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
- Only Salla can be connected (read-only). Amazon.sa and noon fees and costs are entered
  by hand (their APIs need a company account: Project 2). Zid and Shopify are not
  connected yet.
- Screenshots in `docs/screenshots/` predate the Salla "Real sales" block and the Arabic
  translations; retake them (AR and EN) when a browser is at hand.
