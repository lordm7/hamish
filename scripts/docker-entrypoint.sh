#!/bin/sh
# Container start: apply database migrations, then run the web server.
# The host sets PORT (default 8000). exec makes gunicorn PID 1, so it gets stop signals.
set -e
python manage.py migrate --noinput
exec gunicorn config.wsgi --bind "0.0.0.0:${PORT:-8000}" --workers 2
