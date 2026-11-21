# Hamish (هامش)

## Approach
A multi-seller web platform for the Saudi e-commerce market that shows each seller their **true profit per product
per sales channel** (Amazon.sa, Noon, Salla/Zid/Shopify, physical shops). It will grow into competitor price
tracking, price recommendations and auto-repricing. It also serves beginners (free public calculator) and, later,
suppliers. The current goal is **Project 1: Profit & Pricing Core**, a polished, production-ready demo and portfolio
piece for AI & Automation roles, built over about 12 weeks. The user wants everything perfect: design, backend and frontend.

## Stack & Key Commands
- Language / framework: Python 3.12+, Django 5, HTMX, Tailwind (standalone CLI), PostgreSQL, Docker Compose
- Install: `python -m pip install --user uv` (once), then `python -m uv sync` (uv provides Python 3.13); run uv as `python -m uv ...` if `uv` is not on PATH
- Run/dev: `docker compose up -d db`, `uv run python manage.py migrate`, `uv run python manage.py runserver`
- Fees: `uv run python manage.py load_fees` loads `catalog/fees/*.json` (idempotent; sources in `catalog/fees/SOURCES.md`; re-run after editing the JSON)
- Test: `uv run pytest -v` (needs the docker db up); lint: `uv run ruff check .`
- Build: not set up yet (Dockerfile comes later); CI is `.github/workflows/ci.yml`

## Key Paths
- Design spec (source of truth): `docs/superpowers/specs/2026-11-21-profit-core-design.md`
- Overview PDF for the user: `docs/Hamish-Project-Overview.pdf` (also on the Desktop)
- Planned: `pricing/engine.py` (pure-Python profit engine, no Django imports), `ai/` (swappable AI provider)

## Conventions
- All account-scoped queries go through a scoped manager (`for_account(...)`); never raw `.objects` in views.
- Money uses `Decimal`, rounded to halalas; the engine always works in SAR.
- Fee values must have a source URL and a verified date. Never invent fee numbers.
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

## Pending
- [ ] Write the Project 1 implementation plan (superpowers:writing-plans)
- [ ] Research real Amazon.sa / Noon / Salla / Zid / Shopify fees with sources
