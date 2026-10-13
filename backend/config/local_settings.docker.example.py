"""
Docker Compose overrides for local laptop. Copy to local_settings.py:

    cp config/local_settings.docker.example.py config/local_settings.py

HOST must be Compose service names (db, redis), not 127.0.0.1.

For the droplet use local_settings.docker.server.example.py + docker-compose.prod.yml.
"""
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

DEBUG = True
SECRET_KEY = "dev-only-change-me-meelmate-docker"
ALLOWED_HOSTS = ["localhost", "127.0.0.1"]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": "meelmate",
        "USER": "meelmate",
        "PASSWORD": "meelmate",
        "HOST": "db",
        "PORT": "5432",
    }
}

CELERY_BROKER_URL = "redis://redis:6379/0"
LOG_LEVEL = "INFO"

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
