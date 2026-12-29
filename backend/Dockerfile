# Built by CI for ECS Fargate. Never used locally — see LOCAL-SETUP.md for
# native (no Docker) development.

FROM python:3.12-slim AS builder

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY requirements/base.txt requirements/prod.txt requirements/
RUN pip install --no-cache-dir -r requirements/prod.txt


FROM python:3.12-slim AS runtime

# libpango/libharfbuzz: WeasyPrint's text layout for invoice/receipt PDFs.
# Fonts are bundled in the app (apps/finance/payment/pdf_assets/fonts).
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    libpango-1.0-0 \
    libpangoft2-1.0-0 \
    libharfbuzz-subset0 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system app \
    && useradd --system --gid app --create-home --home-dir /home/app app
# A real, writable $HOME: gunicorn's control server (27.x) writes there and
# logged "Permission denied: '/home/app'" when the user had no home dir.
ENV HOME=/home/app

COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DJANGO_SETTINGS_MODULE=config.settings.prod

WORKDIR /app
COPY . .
# Pre-create staticfiles so a fresh named volume mounted here inherits app ownership.
RUN mkdir -p /app/staticfiles && chown -R app:app /app

USER app

EXPOSE 8000
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "4"]
