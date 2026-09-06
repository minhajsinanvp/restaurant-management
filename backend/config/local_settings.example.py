"""
Local / laptop overrides. Copy to local_settings.py and edit.

    cp config/local_settings.example.py config/local_settings.py

local_settings.py is gitignored — never commit real secrets.
"""
from pathlib import Path

# BASE_DIR = backend/ (same as settings.BASE_DIR)
BASE_DIR = Path(__file__).resolve().parent.parent

DEBUG = True
SECRET_KEY = "dev-local-change-me"
ALLOWED_HOSTS = ["localhost", "127.0.0.1"]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

# Postgres on host (without Docker API container):
# DATABASES = {
#     "default": {
#         "ENGINE": "django.db.backends.postgresql",
#         "NAME": "meelmate",
#         "USER": "meelmate",
#         "PASSWORD": "meelmate",
#         "HOST": "127.0.0.1",
#         "PORT": "5432",
#     }
# }

CELERY_BROKER_URL = "redis://127.0.0.1:6379/0"
LOG_LEVEL = "DEBUG"

# Third-party / env-specific credentials (fill when you use them)
RAZORPAY_KEY_ID = ""
RAZORPAY_KEY_SECRET = ""
SMS_API_KEY = ""
EMAIL_HOST_PASSWORD = ""
