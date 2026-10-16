"""Readiness probe (``GET /health/ready/``) — contract in docs/v2/types/api-envelope.md.

``GET /health/`` (``apps.core.views.health``) stays a dependency-free liveness check for the
container healthcheck; this view is what external uptime monitors / the status page poll.

Checks: database ``SELECT 1``, Redis PING on the Celery broker, no unapplied migrations.
Failures are logged with the exception; the public payload carries only check names,
``status`` and timings (never hostnames, DSNs or exception text).
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable

from django.conf import settings
from django.db import connections
from django.db.migrations.executor import MigrationExecutor
from django.views.decorators.cache import never_cache
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from apps.core.exceptions import envelope, error_envelope

logger = logging.getLogger(__name__)

OK, ERROR, SKIPPED = "ok", "error", "skipped"
_REDIS_TIMEOUT_S = 1.5

# Once a process has seen "no unapplied migrations" it can only change with a new deploy
# (new code = new process), so the (relatively costly) graph walk runs once per worker.
_migrations_clean = False
_migrations_lock = threading.Lock()


class CheckFailed(Exception):
    """A check ran and reported a problem (``extra`` goes into the public payload)."""

    def __init__(self, message: str, **extra):
        super().__init__(message)
        self.extra = extra


class CheckSkipped(Exception):
    pass


def check_database() -> dict:
    with connections["default"].cursor() as cursor:
        cursor.execute("SELECT 1")
        row = cursor.fetchone()
    if not row or row[0] != 1:
        raise CheckFailed("unexpected SELECT 1 result")
    return {}


def redis_url() -> str:
    return str(getattr(settings, "HEALTH_REDIS_URL", "") or getattr(settings, "CELERY_BROKER_URL", "") or "")


def check_redis() -> dict:
    url = redis_url()
    if not url.startswith(("redis://", "rediss://")):
        raise CheckSkipped("broker is not redis")
    import redis  # lazy: only the readiness probe needs a raw client

    client = redis.Redis.from_url(
        url,
        socket_connect_timeout=_REDIS_TIMEOUT_S,
        socket_timeout=_REDIS_TIMEOUT_S,
        health_check_interval=0,
    )
    try:
        if not client.ping():
            raise CheckFailed("PING returned false")
    finally:
        client.close()
    return {}


def check_migrations() -> dict:
    global _migrations_clean
    if _migrations_clean:
        return {}
    with _migrations_lock:
        if _migrations_clean:
            return {}
        executor = MigrationExecutor(connections["default"])
        plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
        if plan:
            raise CheckFailed("unapplied migrations", pending=len(plan))
        _migrations_clean = True
    return {}


def reset_migration_cache() -> None:
    """Tests only."""
    global _migrations_clean
    _migrations_clean = False


CHECKS: dict[str, Callable[[], dict]] = {
    "database": check_database,
    "redis": check_redis,
    "migrations": check_migrations,
}


def _run(name: str, fn: Callable[[], dict]) -> dict:
    started = time.perf_counter()
    try:
        extra = fn() or {}
        result = {"status": OK, **extra}
    except CheckSkipped:
        result = {"status": SKIPPED}
    except CheckFailed as exc:
        logger.error("health_ready_check_failed", extra={"check": name, "reason": str(exc)})
        result = {"status": ERROR, **exc.extra}
    except Exception:  # noqa: BLE001 — any dependency failure means "not ready"
        logger.exception("health_ready_check_failed", extra={"check": name})
        result = {"status": ERROR}
    result["ms"] = round((time.perf_counter() - started) * 1000, 1)
    return result


def run_checks() -> dict:
    """``{"status": "ok"|"error", "release": ..., "checks": {...}}``."""
    checks = {name: _run(name, fn) for name, fn in CHECKS.items()}
    healthy = all(c["status"] != ERROR for c in checks.values())
    return {
        "status": OK if healthy else ERROR,
        "release": getattr(settings, "APP_RELEASE", "") or None,
        "checks": checks,
    }


@never_cache
@api_view(["GET", "HEAD"])
@permission_classes([AllowAny])
@throttle_classes([])
def health_ready(request):
    payload = run_checks()
    rid = getattr(request, "request_id", None)
    if payload["status"] == OK:
        return Response(envelope(data=payload, request_id=rid))
    return Response(
        error_envelope(
            code="not_ready",
            message="Service not ready",
            details=payload,
            request_id=rid,
        ),
        status=503,
    )
