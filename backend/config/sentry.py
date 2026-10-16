"""Backend error reporting (Sentry) — fully off unless ``SENTRY_DSN`` is set.

* ``sentry_sdk`` is imported lazily, so a container built before the dependency was added
  keeps working (``init_sentry`` logs a warning and returns False).
* ``send_default_pii=False``, request bodies off by default, local variables off by default.
* ``scrub_event`` removes credentials before anything leaves the process: Authorization,
  cookies, ``X-Manager-Approval``, tokens, PINs, passwords, OTP/handoff codes — in headers,
  query strings, bodies, extra/context data and breadcrumbs.
* ``SentryContextMiddleware`` tags every event with ``request_id`` and the tenant slug.

Settings / env (config/settings.py): SENTRY_DSN, SENTRY_ENVIRONMENT, SENTRY_RELEASE (also
APP_RELEASE), SENTRY_TRACES_SAMPLE_RATE (default 0), SENTRY_SEND_REQUEST_BODIES (default
"never"), SENTRY_INCLUDE_LOCALS (default off).
"""
from __future__ import annotations

import logging
import re
from typing import Any
from urllib.parse import parse_qsl, urlencode

logger = logging.getLogger(__name__)

FILTERED = "[Filtered]"

# Exact keys (the one-time handoff ``code`` — ``branch_code`` / ``currency_code`` stay) ...
_EXACT = frozenset({"code", "mmcode", "session"})
# ... whole-word tokens (``manager_pin``, ``new_pin``, ``otp``) ...
_WORD_RE = re.compile(
    r"(?:^|[_\-\s.])(?:pin|pins|otp|dsn|sig|signature|jwt|bearer)(?:$|[_\-\s.\d])",
    re.IGNORECASE,
)
# ... and substrings that are sensitive wherever they appear in a key.
_SUBSTRINGS = (
    "password",
    "passwd",
    "secret",
    "token",
    "authorization",
    "approval",
    "cookie",
    "sessionid",
    "session_key",
    "csrf",
    "api_key",
    "apikey",
    "private_key",
    "credential",
    "x-api-key",
)
# Free-text values that carry a credential (``Token abc``, ``PrintAgent abc``, ``Bearer abc``).
_AUTH_VALUE_RE = re.compile(r"\b(Token|Bearer|Basic|PrintAgent)\s+[A-Za-z0-9._~+/=-]{8,}", re.IGNORECASE)
_MAX_DEPTH = 12


def is_sensitive_key(key: Any) -> bool:
    if not isinstance(key, str):
        return False
    low = key.lower()
    if low in _EXACT or any(s in low for s in _SUBSTRINGS):
        return True
    return bool(_WORD_RE.search(low))


def _scrub_str(value: str) -> str:
    return _AUTH_VALUE_RE.sub(lambda m: f"{m.group(1)} {FILTERED}", value)


def scrub(value: Any, depth: int = 0) -> Any:
    """Recursively replace values under sensitive keys; returns a new structure."""
    if depth > _MAX_DEPTH:
        return value
    if isinstance(value, dict):
        return {
            k: (FILTERED if is_sensitive_key(k) and v not in (None, "") else scrub(v, depth + 1))
            for k, v in value.items()
        }
    if isinstance(value, list):
        # Sentry sends headers / cookies as [[name, value], ...] in some payloads.
        out = []
        for item in value:
            if (
                isinstance(item, (list, tuple))
                and len(item) == 2
                and is_sensitive_key(item[0])
            ):
                out.append([item[0], FILTERED])
            else:
                out.append(scrub(item, depth + 1))
        return out
    if isinstance(value, tuple):
        return tuple(scrub(list(value), depth))
    if isinstance(value, str):
        return _scrub_str(value)
    return value


def _scrub_query_string(qs: Any) -> Any:
    if isinstance(qs, str):
        pairs = parse_qsl(qs, keep_blank_values=True)
        return urlencode([(k, FILTERED if is_sensitive_key(k) else v) for k, v in pairs])
    return scrub(qs)


def scrub_event(event: dict, hint: dict | None = None) -> dict:
    """``before_send`` / ``before_send_transaction`` hook."""
    request = event.get("request")
    if isinstance(request, dict):
        if "query_string" in request:
            request["query_string"] = _scrub_query_string(request["query_string"])
        request.pop("cookies", None)
        for key in ("headers", "data", "env"):
            if key in request:
                request[key] = scrub(request[key])
        if isinstance(request.get("url"), str) and "?" in request["url"]:
            base, _, qs = request["url"].partition("?")
            request["url"] = f"{base}?{_scrub_query_string(qs)}"
    for key in ("extra", "contexts", "tags"):
        if key in event:
            event[key] = scrub(event[key])
    crumbs = event.get("breadcrumbs")
    if isinstance(crumbs, dict) and isinstance(crumbs.get("values"), list):
        crumbs["values"] = [scrub(c) for c in crumbs["values"]]
    elif isinstance(crumbs, list):
        event["breadcrumbs"] = [scrub(c) for c in crumbs]
    # Exception messages / log lines can embed an Authorization value.
    for exc in (event.get("exception") or {}).get("values") or []:
        if isinstance(exc.get("value"), str):
            exc["value"] = _scrub_str(exc["value"])
        for frame in ((exc.get("stacktrace") or {}).get("frames") or []):
            if "vars" in frame:
                frame["vars"] = scrub(frame["vars"])
    logentry = event.get("logentry")
    if isinstance(logentry, dict):
        for k in ("message", "formatted"):
            if isinstance(logentry.get(k), str):
                logentry[k] = _scrub_str(logentry[k])
        if "params" in logentry:
            logentry["params"] = scrub(logentry["params"])
    user = event.get("user")
    if isinstance(user, dict):
        # Never ship emails / IPs / usernames; an opaque id is enough to correlate.
        event["user"] = {k: v for k, v in user.items() if k == "id"}
    return event


def scrub_breadcrumb(crumb: dict, hint: dict | None = None) -> dict:
    return scrub(crumb)


def init_sentry(
    *,
    dsn: str,
    environment: str,
    release: str | None,
    traces_sample_rate: float = 0.0,
    send_request_bodies: str = "never",
    include_local_variables: bool = False,
) -> bool:
    """Initialise sentry_sdk (Django + Celery). Returns False when the SDK is missing."""
    try:
        import sentry_sdk
        from sentry_sdk.integrations.celery import CeleryIntegration
        from sentry_sdk.integrations.django import DjangoIntegration
        from sentry_sdk.integrations.logging import ignore_logger
    except ImportError:
        logger.warning("sentry_sdk_not_installed: SENTRY_DSN is set but sentry-sdk is missing")
        return False

    sentry_sdk.init(
        dsn=dsn,
        environment=environment,
        release=release or None,
        integrations=[DjangoIntegration(), CeleryIntegration(monitor_beat_tasks=False)],
        send_default_pii=False,
        max_request_body_size=send_request_bodies,
        include_local_variables=include_local_variables,
        traces_sample_rate=traces_sample_rate,
        before_send=scrub_event,
        before_send_transaction=scrub_event,
        before_breadcrumb=scrub_breadcrumb,
    )
    # Bots probing the droplet IP / random hosts would otherwise flood the project.
    ignore_logger("django.security.DisallowedHost")
    return True


class SentryContextMiddleware:
    """Tag events with request_id + tenant. Installed after TenantMiddleware only when
    Sentry is initialised (config/settings.py)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        try:
            import sentry_sdk

            request_id = getattr(request, "request_id", None)
            if request_id:
                sentry_sdk.set_tag("request_id", request_id)
            tenant = getattr(request, "tenant", None)
            sentry_sdk.set_tag("tenant", getattr(tenant, "slug", None) or "-")
            branch = getattr(request, "branch", None)
            if branch is not None and getattr(branch, "pk", None) is not None:
                sentry_sdk.set_tag("branch_id", str(branch.pk))
        except Exception:  # noqa: BLE001 — telemetry must never break a request
            pass
        return self.get_response(request)
