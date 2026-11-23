#!/bin/sh
# Container start: apply database migrations, then run the web server.
# --timeout 60: an inline market search can take up to 30 s (gunicorn kills at 30 s by default).
# The host sets PORT (default 8000). exec makes gunicorn PID 1, so it gets stop signals.
set -e
python manage.py migrate --noinput
exec gunicorn config.wsgi --bind "0.0.0.0:${PORT:-8000}" --workers 2 --timeout 60
