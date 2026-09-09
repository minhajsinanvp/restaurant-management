"""
Server template for droplet meelmate (api.meelmate.in).

On server:
  cp backend/config/local_settings.docker.server.example.py \\
     backend/config/local_settings.py
  # then set a real SECRET_KEY
"""
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

DEBUG = False
SECRET_KEY = "CHANGE-ME-TO-A-LONG-RANDOM-STRING"
ALLOWED_HOSTS = [
    "meelmate.in",
    "www.meelmate.in",
    "api.meelmate.in",
    "pos.meelmate.in",
    "admin.meelmate.in",
    "kds.meelmate.in",
    "165.22.223.64",
    "localhost",
    "127.0.0.1",
]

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

CORS_ALLOW_ALL_ORIGINS = False
CORS_ALLOWED_ORIGINS = [
    "https://meelmate.in",
    "https://www.meelmate.in",
    "https://pos.meelmate.in",
    "https://admin.meelmate.in",
    "https://kds.meelmate.in",
    "http://127.0.0.1:3000",
    "http://localhost:3000",
    "http://127.0.0.1:3001",
    "http://localhost:3001",
]
CSRF_TRUSTED_ORIGINS = list(CORS_ALLOWED_ORIGINS) + [
    "https://api.meelmate.in",
]

RAZORPAY_KEY_ID = ""
RAZORPAY_KEY_SECRET = ""
SMS_API_KEY = ""
EMAIL_HOST_PASSWORD = ""
