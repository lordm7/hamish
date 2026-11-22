# Production image: Django + gunicorn, with the Tailwind CSS built and static files collected.
# Build:  docker build -t hamish .
# Run:    docker run -p 8000:8000 --env-file prod.env hamish   (see README / .env.example)
FROM python:3.14-slim

# No .pyc files, unbuffered logs; uv copies files (no hard links) into the venv.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    PATH="/app/.venv/bin:$PATH" \
    PORT=8000

# gettext provides msgfmt, which `compilemessages` needs for the Arabic translations.
RUN apt-get update \
    && apt-get install -y --no-install-recommends gettext \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir uv

WORKDIR /app

# Dependencies first: this layer is cached until pyproject.toml / uv.lock change.
# --locked fails if uv.lock is out of date; --no-dev leaves out pytest and ruff.
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --locked --no-dev --no-install-project

COPY . .

# Build the CSS (the standalone Tailwind CLI for this machine, hash-verified), then collect
# static files for WhiteNoise and compile the translations. The Tailwind source is deleted
# first: it is not served, and collectstatic would choke on its `@import "tailwindcss"`.
# The temporary settings only let `manage.py` start: nothing secret is baked into the image.
RUN python scripts/get_tailwind.py \
    && bin/tailwindcss -i web/static/src/input.css -o web/static/dist/app.css --minify \
    && rm -rf bin web/static/src \
    && export DEBUG=true SECRET_KEY=build-only \
    && python manage.py collectstatic --noinput \
    && if [ -d locale ]; then python manage.py compilemessages; fi

# Never run as root inside the container.
RUN useradd --system --create-home --uid 10001 hamish \
    && sed -i 's/\r$//' scripts/docker-entrypoint.sh \
    && chmod +x scripts/docker-entrypoint.sh
USER hamish

EXPOSE 8000

# Marks the container unhealthy if /healthz stops answering (see scripts/healthcheck.py).
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "scripts/healthcheck.py"]

ENTRYPOINT ["scripts/docker-entrypoint.sh"]
