# Hamish (هامش)

Multi-seller profit platform for the Saudi market (Django + HTMX + PostgreSQL).

## Quick start
```
python -m pip install --user uv      # once
docker compose up -d db              # dev database
uv sync
uv run python manage.py migrate
uv run python manage.py load_fees     # load the researched fee tables (idempotent)
uv run python manage.py runserver
uv run pytest                        # tests
uv run ruff check .                  # lint
```
Copy `.env.example` to `.env` to override settings (optional).

## Frontend (CSS + HTMX)
Styles use the Tailwind CSS v4 standalone CLI (no Node needed). The built CSS is gitignored,
so build it once after cloning and whenever templates or `web/static/src/input.css` change:
```
python scripts/get_tailwind.py        # once: downloads the pinned Tailwind CLI (v4.3.3) into bin/, sha256-checked
bin/tailwindcss -i web/static/src/input.css -o web/static/dist/app.css --minify
bin/tailwindcss -i web/static/src/input.css -o web/static/dist/app.css --watch   # while editing
```
(On Windows the binary is `bin/tailwindcss.exe`.) Tests do not need the built file.

HTMX is vendored at `web/static/vendor/htmx.min.js`: htmx 2.0.11, downloaded from
https://cdn.jsdelivr.net/npm/htmx.org@2.0.11/dist/htmx.min.js

With `DEBUG=True`, `/en/_styleguide/` (or `/ar/_styleguide/`) shows every design component.
Screenshots of the main pages are in `docs/screenshots/`.
