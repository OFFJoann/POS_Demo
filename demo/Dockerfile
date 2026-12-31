# Imagen de demo p?blica (sin BD, sin secretos, estado en RAM por visitante)
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1     PYTHONUNBUFFERED=1     PIP_NO_CACHE_DIR=1     PIP_DISABLE_PIP_VERSION_CHECK=1     DJANGO_SETTINGS_MODULE=config.settings_demo

RUN apt-get update && apt-get install -y --no-install-recommends     libjpeg62-turbo-dev zlib1g-dev libpng-dev     && rm -rf /var/lib/apt/lists/*

RUN groupadd -r -g 1000 appuser && useradd -r -u 1000 -g appuser -d /app appuser
WORKDIR /app

COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY --chown=appuser:appuser . .

RUN mkdir -p /app/staticfiles     && chmod +x /app/docker/entrypoint.sh     && python manage.py collectstatic --noinput     && chown -R appuser:appuser /app

USER appuser
EXPOSE 8000
ENTRYPOINT ["/app/docker/entrypoint.sh"]
