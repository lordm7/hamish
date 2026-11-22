#!/usr/bin/env bash
# Generate or compile Arabic message files using the Docker image (which has gettext).
# Usage:
#   scripts/i18n.sh make      Extract translatable strings into locale/ar/LC_MESSAGES/django.po
#   scripts/i18n.sh compile   Compile .po -> .mo
#
# GNU gettext is NOT installed on the Windows dev PC, so this script runs the Django
# management commands inside the Docker image (built by Task 1).
set -euo pipefail

IMAGE="hamish"

case "${1:-}" in
  make)
    docker run --rm -v "$PWD:/app" -w /app "$IMAGE" \
      python manage.py makemessages -l ar --ignore=.venv --ignore=bin
    ;;
  compile)
    docker run --rm -v "$PWD:/app" -w /app "$IMAGE" \
      python manage.py compilemessages
    ;;
  *)
    echo "Usage: $0 make|compile" >&2
    exit 1
    ;;
esac
