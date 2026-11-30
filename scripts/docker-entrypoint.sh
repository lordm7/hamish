#!/bin/sh
# Container start: apply database migrations, refresh the fee tables, then run the web server.
# load_fees is idempotent (see catalog/management/commands/load_fees.py), so running it on
# every start means an edit to catalog/fees/*.json reaches production with the next deploy,
# and nobody has to remember to run it by hand.
# --timeout 60: an inline market search can take up to 30 s (gunicorn kills at 30 s by default).
# The host sets PORT (default 8000). exec makes gunicorn PID 1, so it gets stop signals.
set -e
python manage.py migrate --noinput
python manage.py load_fees
exec gunicorn config.wsgi --bind "0.0.0.0:${PORT:-8000}" --workers 2 --timeout 60
