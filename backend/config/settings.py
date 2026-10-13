"""MeelMate ERP V2 Django settings.

Secrets and env-specific values live in ``local_settings.py`` (gitignored).
Copy ``local_settings.example.py`` (laptop) or ``local_settings.docker.example.py`` (Compose).
"""
from __future__ import annotations

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

# ---------------------------------------------------------------------------
# Defaults (Postgres — same engine as production)
# Override in local_settings.py: SECRET_KEY, DEBUG, ALLOWED_HOSTS, DATABASES,
# CELERY_BROKER_URL, LOG_LEVEL, CORS_*, and any API keys.
# ---------------------------------------------------------------------------
SECRET_KEY = "dev-only-change-me-meelmate-erp-v2-not-for-production"
DEBUG = True
# PRODUCTION = True (local_settings) or DJANGO_PRODUCTION=1 (env) turns on the
# HTTPS / cookie / header hardening below and refuses placeholder secrets.
PRODUCTION = False
ALLOWED_HOSTS = ["localhost", "127.0.0.1"]
# Cafe hosts are ``{slug}.{TENANT_BASE_DOMAIN}`` (see TenantMiddleware).
TENANT_BASE_DOMAIN = "meelmate.in"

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
CELERY_RESULT_BACKEND = CELERY_BROKER_URL
LOG_LEVEL = "INFO"

# Staff API tokens expire after this many days (0 / None = never). See
# apps.core.authentication.ExpiringTokenAuthentication.
AUTH_TOKEN_TTL_DAYS = 30
# Per-IP throttles for anonymous endpoints (apps.core.throttling). None disables a scope.
MEELMATE_THROTTLE_RATES = {"login": "10/min", "ops_login": "10/min", "enquiry": "5/min"}
# Reverse proxies in front of gunicorn (Caddy = 1) — used for the client IP in throttles.
NUM_PROXIES = None
# Browser origins allowed to call the API (never allow-all). Production cafe
# origins https://{TENANT_BASE_DOMAIN} and https://*.{TENANT_BASE_DOMAIN} are
# added automatically; add LAN / extra origins via CORS_EXTRA_ORIGINS.
CORS_ALLOWED_ORIGINS = [
    "http://127.0.0.1:3000",
    "http://localhost:3000",
    "http://127.0.0.1:3001",
    "http://localhost:3001",
]
CORS_EXTRA_ORIGINS: list[str] = []

# Future keys — declare here, fill real values in local_settings.py
RAZORPAY_KEY_ID = ""
RAZORPAY_KEY_SECRET = ""
SMS_API_KEY = ""
EMAIL_HOST_PASSWORD = ""

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework.authtoken",
    "corsheaders",
    "apps.core",
    "apps.catalog",
    "apps.inventory",
    "apps.billing",
    "apps.fiscal",
    "apps.tables",
    "apps.orders",
    "apps.reporting",
    "apps.printjobs",
    "apps.audit",
    "apps.cashdesk",
    "apps.sync",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "apps.core.middleware.CorrelationIdMiddleware",
    "apps.core.middleware.TenantMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

AUTH_USER_MODEL = "core.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedStaticFilesStorage",
    },
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
TEST_RUNNER = "config.test_runner.MeelmateTestRunner"

REST_FRAMEWORK = {
    # The PrintAgent shop token is deliberately NOT a default authenticator: only the
    # print-job agent endpoints opt in (apps/printjobs/views.py _AGENT_OR_STAFF).
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.core.authentication.ExpiringTokenAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    # Defence in depth: a view that forgets @permission_classes still requires an
    # active staff user of the resolved shop. Public views opt out explicitly
    # (apps.core.permissions.PUBLIC_ENDPOINTS).
    "DEFAULT_PERMISSION_CLASSES": [
        "apps.core.permissions.IsTenantMember",
    ],
    "EXCEPTION_HANDLER": "apps.core.exceptions.envelope_exception_handler",
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "json": {
            "()": "pythonjsonlogger.jsonlogger.JsonFormatter",
            "fmt": "%(asctime)s %(levelname)s %(name)s %(message)s %(request_id)s",
        },
    },
    "filters": {
        "request_id": {
            "()": "apps.core.logging.RequestIdFilter",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "json",
            "filters": ["request_id"],
        },
    },
    "root": {
        "handlers": ["console"],
        "level": LOG_LEVEL,
    },
}

# ---------------------------------------------------------------------------
# Env-specific overrides (credentials, DB, hosts, third-party keys)
# ---------------------------------------------------------------------------
try:
    from .local_settings import *  # noqa: F401,F403
except ImportError:
    pass

# ---------------------------------------------------------------------------
# Env overrides (production compose passes secrets as env, never in git)
# ---------------------------------------------------------------------------
def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY") or SECRET_KEY
PRODUCTION = _env_bool("DJANGO_PRODUCTION", PRODUCTION)
DEBUG = _env_bool("DJANGO_DEBUG", DEBUG)
# Separate test DB per concurrent run (parallel agents / CI shards).
if os.environ.get("DJANGO_TEST_DB_NAME"):
    DATABASES["default"].setdefault("TEST", {})["NAME"] = os.environ["DJANGO_TEST_DB_NAME"]
if os.environ.get("DJANGO_ALLOWED_HOSTS"):
    ALLOWED_HOSTS = [h.strip() for h in os.environ["DJANGO_ALLOWED_HOSTS"].split(",") if h.strip()]

# Derived after local_settings so DEBUG / broker overrides apply
from corsheaders.defaults import default_headers  # noqa: E402

CORS_ALLOW_HEADERS = (
    *default_headers,  # includes authorization, content-type
    "x-tenant-slug",
    "x-request-id",
    "x-branch-id",
    "x-branch-code",
    "x-manager-approval",
)
CORS_EXPOSE_HEADERS = ["x-request-id"]
# Explicit allowlist only — allow-all is never enabled, even with DEBUG.
CORS_ALLOW_ALL_ORIGINS = False
CORS_ALLOWED_ORIGINS = list(dict.fromkeys([*CORS_ALLOWED_ORIGINS, *CORS_EXTRA_ORIGINS]))
_tenant_domain_re = TENANT_BASE_DOMAIN.strip(".").replace(".", r"\.")
CORS_ALLOWED_ORIGIN_REGEXES = list(
    dict.fromkeys(
        [
            *globals().get("CORS_ALLOWED_ORIGIN_REGEXES", []),
            rf"^https://([a-z0-9-]+\.)?{_tenant_domain_re}$",
        ]
    )
)
CELERY_RESULT_BACKEND = CELERY_BROKER_URL
LOGGING["root"]["level"] = LOG_LEVEL
REST_FRAMEWORK["NUM_PROXIES"] = NUM_PROXIES

# ---------------------------------------------------------------------------
# Production hardening (PRODUCTION flag) — `manage.py check --deploy` clean.
# ---------------------------------------------------------------------------
_PLACEHOLDER_MARKERS = ("change-me", "changeme", "dev-only", "dev-local", "insecure")


def _is_placeholder_secret(key: str) -> bool:
    low = (key or "").lower()
    return len(low) < 50 or any(m in low for m in _PLACEHOLDER_MARKERS)


if PRODUCTION:
    DEBUG = False
    if _is_placeholder_secret(SECRET_KEY):
        raise ImproperlyConfigured(
            "PRODUCTION=True needs a real SECRET_KEY (>= 50 random chars) via "
            "DJANGO_SECRET_KEY or local_settings.py."
        )
    _db_password = DATABASES["default"].get("PASSWORD") or ""
    if DATABASES["default"].get("ENGINE", "").endswith("postgresql") and _db_password in ("", "meelmate"):
        raise ImproperlyConfigured(
            "PRODUCTION=True refuses the default Postgres password; set POSTGRES_PASSWORD."
        )
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")  # Caddy terminates TLS
    SECURE_SSL_REDIRECT = True
    # Container healthcheck hits plain http://127.0.0.1:8000/health/.
    SECURE_REDIRECT_EXEMPT = [r"^health/$"]
    SECURE_HSTS_SECONDS = globals().get("SECURE_HSTS_SECONDS", 31536000)
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = globals().get("SECURE_HSTS_PRELOAD", True)
    SECURE_CONTENT_TYPE_NOSNIFF = True
    SECURE_REFERRER_POLICY = "same-origin"
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SESSION_COOKIE_HTTPONLY = True
    X_FRAME_OPTIONS = "DENY"
