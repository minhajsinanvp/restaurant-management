"""
Docker Compose overrides for local laptop. Copy to local_settings.py:

    cp config/local_settings.docker.example.py config/local_settings.py

HOST must be Compose service names (db, redis), not 127.0.0.1.

For a public droplet, set DEBUG=False, a real SECRET_KEY, and
CORS_ALLOWED_ORIGINS to your POS origin(s).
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

# POS on :3000 when DEBUG=False — set explicitly:
# CORS_ALLOWED_ORIGINS = ["http://127.0.0.1:3000", "http://localhost:3000"]

RAZORPAY_KEY_ID = ""
RAZORPAY_KEY_SECRET = ""
SMS_API_KEY = ""
EMAIL_HOST_PASSWORD = ""
