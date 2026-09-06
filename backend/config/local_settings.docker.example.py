"""
Docker Compose / droplet overrides. Copy to local_settings.py on the host:

    cp config/local_settings.docker.example.py config/local_settings.py

Compose mounts this file into the API container. HOST must be service names
(db, redis), not 127.0.0.1.
"""
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

DEBUG = False
SECRET_KEY = "change-me-to-a-long-random-string-on-the-server"
ALLOWED_HOSTS = ["localhost", "127.0.0.1"]  # add your domain + droplet IP

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": "meelmate",
        "USER": "meelmate",
        "PASSWORD": "meelmate",  # match docker-compose db service
        "HOST": "db",
        "PORT": "5432",
    }
}

CELERY_BROKER_URL = "redis://redis:6379/0"
LOG_LEVEL = "INFO"

RAZORPAY_KEY_ID = ""
RAZORPAY_KEY_SECRET = ""
SMS_API_KEY = ""
EMAIL_HOST_PASSWORD = ""
