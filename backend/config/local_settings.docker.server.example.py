"""
Server template for droplet meelmate (api.meelmate.in) — used with docker-compose.prod.yml.

On server:
  cp backend/config/local_settings.docker.server.example.py \\
     backend/config/local_settings.py
  cp .env.prod.example .env.prod   # fill DJANGO_SECRET_KEY, POSTGRES_PASSWORD, REDIS_PASSWORD

Secrets come from the environment (.env.prod → compose), never from this file.
PRODUCTION = True turns on HSTS / SSL redirect / secure cookies and refuses to start
with a placeholder SECRET_KEY or the default Postgres password (config/settings.py).
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

PRODUCTION = True
DEBUG = False
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "CHANGE-ME-TO-A-LONG-RANDOM-STRING")
# Leading-dot allows all ``*.meelmate.in`` cafe hosts.
ALLOWED_HOSTS = [
    ".meelmate.in",
    "meelmate.in",
    "165.22.223.64",
    "localhost",
    "127.0.0.1",
]
TENANT_BASE_DOMAIN = "meelmate.in"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("POSTGRES_DB", "meelmate"),
        "USER": os.environ.get("POSTGRES_USER", "meelmate"),
        "PASSWORD": os.environ.get("POSTGRES_PASSWORD", ""),
        "HOST": "db",
        "PORT": "5432",
    }
}

_REDIS_PASSWORD = os.environ.get("REDIS_PASSWORD", "")
_REDIS_AUTH = f":{_REDIS_PASSWORD}@" if _REDIS_PASSWORD else ""
CELERY_BROKER_URL = f"redis://{_REDIS_AUTH}redis:6379/0"
# Shared cache so login/enquiry throttles count across all gunicorn workers.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": f"redis://{_REDIS_AUTH}redis:6379/1",
    }
}
LOG_LEVEL = "INFO"
# Also from the environment (config/settings.py, docker-compose.prod.yml → .env.prod):
#   SENTRY_DSN / SENTRY_ENVIRONMENT / SENTRY_RELEASE / SENTRY_TRACES_SAMPLE_RATE (off when unset),
#   DJANGO_LOG_LEVEL, DJANGO_SERVE_MEDIA (default off with PRODUCTION: Caddy serves /media/).

# Caddy is the single reverse proxy in front of gunicorn (client IP for throttles).
NUM_PROXIES = 1
# Staff API token lifetime (days).
AUTH_TOKEN_TTL_DAYS = int(os.environ.get("AUTH_TOKEN_TTL_DAYS", "30"))

# Production browser origins only. https://meelmate.in and https://*.meelmate.in are
# added automatically from TENANT_BASE_DOMAIN (config/settings.py).
CORS_ALLOWED_ORIGINS = ["https://meelmate.in", "https://www.meelmate.in"]
CSRF_TRUSTED_ORIGINS = [
    "https://meelmate.in",
    "https://www.meelmate.in",
    "https://api.meelmate.in",
]

RAZORPAY_KEY_ID = ""
RAZORPAY_KEY_SECRET = ""
SMS_API_KEY = ""
EMAIL_HOST_PASSWORD = ""
