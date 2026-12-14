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

# Celery (worker + beat services in docker-compose.prod.yml; tasks in apps/*/tasks.py are
# autodiscovered, beat schedule lives in config/celery.py). Prod broker URL carries the
# Redis password (local_settings.docker.server.example.py) or comes from CELERY_BROKER_URL.
CELERY_TIMEZONE = "UTC"
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_WORKER_HIJACK_ROOT_LOGGER = False  # keep the JSON LOGGING config below
CELERY_TASK_SOFT_TIME_LIMIT = 240
CELERY_TASK_TIME_LIMIT = 300
CELERY_RESULT_EXPIRES = 24 * 3600
CELERY_TASK_SEND_SENT_EVENT = False
CELERY_WORKER_SEND_TASK_EVENTS = False

# Request size caps. Non-file request bodies above DATA_UPLOAD_MAX_MEMORY_SIZE are
# rejected (offline sync batches are the largest JSON bodies); uploaded files above
# FILE_UPLOAD_MAX_MEMORY_SIZE stream to a temp file. Caddy caps the whole request
# (deploy/Caddyfile.example). Per-image type/size validation lives in apps.catalog.
DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
# World-readable so host/compose Caddy can serve /media/ from the shared directory.
FILE_UPLOAD_PERMISSIONS = 0o644
FILE_UPLOAD_DIRECTORY_PERMISSIONS = 0o755
# Django serves /media/ only when True. None → ``not PRODUCTION`` (Caddy serves it in prod).
SERVE_MEDIA = None

# Sentry (backend) — entirely off unless SENTRY_DSN is set (env wins; config/sentry.py).
SENTRY_DSN = ""
SENTRY_ENVIRONMENT = ""
SENTRY_TRACES_SAMPLE_RATE = 0.0
# Deployed git SHA / tag (SENTRY_RELEASE or APP_RELEASE env); shown by /health/ready/.
APP_RELEASE = ""
# Readiness probe Redis URL; empty → CELERY_BROKER_URL.
HEALTH_REDIS_URL = ""
# Liveness + readiness probes: never redirected to HTTPS (container healthchecks use plain
# http://127.0.0.1:8000). Contract: docs/v2/types/api-envelope.md.
HEALTH_REDIRECT_EXEMPT = [r"^health/$", r"^health/ready/$"]
# Attendance devices push over plain HTTP (old firmware has no TLS) — docs/v2/types/biometric.md.
DEVICE_REDIRECT_EXEMPT = [r"^iclock/"]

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
    "apps.biometric",
    "apps.expenses",
    "apps.payroll",
    "apps.production",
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
    # Idle print-app poll → [] before the shop lookup (print-jobs.md § Idle answer).
    "apps.printjobs.middleware.PrintAgentIdlePollMiddleware",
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


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name) or default)
    except (TypeError, ValueError):
        return default


SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY") or SECRET_KEY
PRODUCTION = _env_bool("DJANGO_PRODUCTION", PRODUCTION)
DEBUG = _env_bool("DJANGO_DEBUG", DEBUG)
LOG_LEVEL = os.environ.get("DJANGO_LOG_LEVEL") or LOG_LEVEL
CELERY_BROKER_URL = os.environ.get("CELERY_BROKER_URL") or CELERY_BROKER_URL
# Point a one-off process at another database (scripts/ops/restore_test.sh uses a scratch DB).
if os.environ.get("DJANGO_DB_NAME"):
    DATABASES["default"]["NAME"] = os.environ["DJANGO_DB_NAME"]
# Each worker keeps its database connection for a minute instead of opening a new one per
# request (call audit 2026-12-03: ~58,000 connections a day, almost all for polls). Applied
# after local_settings, which replaces DATABASES; a value set there wins. DJANGO_CONN_MAX_AGE=0
# turns it off without a code change.
_conn_max_age = os.environ.get("DJANGO_CONN_MAX_AGE", "").strip()
if _conn_max_age:
    DATABASES["default"]["CONN_MAX_AGE"] = int(_conn_max_age)
else:
    DATABASES["default"].setdefault("CONN_MAX_AGE", 60)
DATABASES["default"].setdefault("CONN_HEALTH_CHECKS", True)
SERVE_MEDIA = _env_bool("DJANGO_SERVE_MEDIA", (not PRODUCTION) if SERVE_MEDIA is None else bool(SERVE_MEDIA))
SENTRY_DSN = os.environ.get("SENTRY_DSN", "").strip() or SENTRY_DSN
SENTRY_ENVIRONMENT = (
    os.environ.get("SENTRY_ENVIRONMENT", "").strip()
    or SENTRY_ENVIRONMENT
    or ("production" if PRODUCTION else "development")
)
SENTRY_TRACES_SAMPLE_RATE = _env_float("SENTRY_TRACES_SAMPLE_RATE", SENTRY_TRACES_SAMPLE_RATE)
APP_RELEASE = (os.environ.get("SENTRY_RELEASE") or os.environ.get("APP_RELEASE") or APP_RELEASE).strip()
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
    "idempotency-key",  # replay-safe POS mutations (offline.md)
    "x-offline-replay",  # outbox resend: no drawer kick for late cash payments (print-jobs.md)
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
    # Container healthchecks hit plain http://127.0.0.1:8000/health/ (and /health/ready/).
    SECURE_REDIRECT_EXEMPT = [
        *HEALTH_REDIRECT_EXEMPT,
        *DEVICE_REDIRECT_EXEMPT,
        *globals().get("SECURE_REDIRECT_EXEMPT", []),
    ]
    SECURE_HSTS_SECONDS = globals().get("SECURE_HSTS_SECONDS", 31536000)
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = globals().get("SECURE_HSTS_PRELOAD", True)
    SECURE_CONTENT_TYPE_NOSNIFF = True
    SECURE_REFERRER_POLICY = "same-origin"
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SESSION_COOKIE_HTTPONLY = True
    X_FRAME_OPTIONS = "DENY"

# ---------------------------------------------------------------------------
# Error reporting — only when SENTRY_DSN is set (config/sentry.py; docs/v2/OPS.md).
# ---------------------------------------------------------------------------
if SENTRY_DSN:
    from config.sentry import init_sentry  # noqa: E402

    if init_sentry(
        dsn=SENTRY_DSN,
        environment=SENTRY_ENVIRONMENT,
        release=APP_RELEASE or None,
        traces_sample_rate=SENTRY_TRACES_SAMPLE_RATE,
        send_request_bodies=os.environ.get("SENTRY_SEND_REQUEST_BODIES", "never"),
        include_local_variables=_env_bool("SENTRY_INCLUDE_LOCALS", False),
    ):
        MIDDLEWARE = [*MIDDLEWARE, "config.sentry.SentryContextMiddleware"]
