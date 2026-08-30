from .base import *  # noqa: F403

DEBUG = True

# Use SQLite when USE_SQLITE=1 for local dev without Docker Postgres
if os.environ.get("USE_SQLITE") == "1":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }
