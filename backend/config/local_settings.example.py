"""
Local / laptop overrides. Copy to local_settings.py and edit.

    cp config/local_settings.example.py config/local_settings.py

Uses Postgres (same engine as production) so local ≈ server.
Start DB: from repo root → docker compose up -d db redis

local_settings.py is gitignored — never commit real secrets.
"""
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

DEBUG = True
SECRET_KEY = "dev-local-change-me"
ALLOWED_HOSTS = ["localhost", "127.0.0.1"]

# Postgres on localhost (API runs on host; DB in Docker or local install)
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": "meelmate",
        "USER": "meelmate",
        "PASSWORD": "meelmate",
        "HOST": "127.0.0.1",
        "PORT": "5432",
    }
}

CELERY_BROKER_URL = "redis://127.0.0.1:6379/0"
LOG_LEVEL = "DEBUG"

# Third-party / env-specific credentials (fill when you use them)
# Local dev: PRODUCTION stays False (no HTTPS redirect / secure cookies).
PRODUCTION = False
# Browser origins for the web app. :3000/:3001 on localhost/127.0.0.1 are allowed by
# default (config/settings.py); add a LAN tablet origin here, e.g.
# CORS_EXTRA_ORIGINS = ["http://192.168.1.20:3000"]
# Staff API token lifetime in days (0 = never expire).
# AUTH_TOKEN_TTL_DAYS = 30

RAZORPAY_KEY_ID = ""
RAZORPAY_KEY_SECRET = ""
SMS_API_KEY = ""
EMAIL_HOST_PASSWORD = ""
