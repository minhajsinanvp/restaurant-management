FROM python:3.13-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# Postgres client tools must match the server major version (postgres:18 in compose):
# pg_dump / pg_restore / psql for scripts/ops (backup service) and `manage.py dbshell`.
# Debian ships an older client, so they come from the PGDG apt repo.
ARG PG_MAJOR=18
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl \
    && install -d /usr/share/postgresql-common/pgdg \
    && curl -fsSL -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc \
       https://www.postgresql.org/media/keys/ACCC4CF8.asc \
    && . /etc/os-release \
    && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt ${VERSION_CODENAME}-pgdg main" \
       > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update && apt-get install -y --no-install-recommends \
       build-essential libpq-dev "postgresql-client-${PG_MAJOR}" \
    && rm -rf /var/lib/apt/lists/*

# requirements.txt = the app (dev compose re-installs it on start);
# requirements-ops.txt = image-only tooling (S3 upload for scripts/ops backups).
COPY requirements.txt requirements-ops.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-ops.txt

COPY . .

EXPOSE 8000

# Use sh so a bind-mounted host copy without +x still starts
ENTRYPOINT ["sh", "/app/entrypoint.sh"]
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000"]
