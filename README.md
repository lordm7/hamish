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
