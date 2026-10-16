"""Staff token auth: many tokens per user (one per device), server-side TTL.

Contract: docs/v2/types/auth.md (Per-device tokens) and pos-permissions.md.

* ``Authorization: Token <key>`` (40 hex chars, same header as DRF's stock auth).
* Keys live in ``core.AuthToken`` as a SHA-256 digest; the raw key is shown once.
* A key is expired when ``expires_at`` has passed **or** it is older than the current
  ``AUTH_TOKEN_TTL_DAYS`` (default 30; 0/None disables). Expired → 401 and the row is deleted.
* ``last_used_at`` is touched at most every ``AUTH_TOKEN_TOUCH_SECONDS`` (default 300).
* Legacy ``rest_framework.authtoken`` keys are upgraded to ``AuthToken`` on first use (keys
  copied by migration ``core.0017`` never hit this path).

Always mint tokens through :func:`issue_token` and revoke through the ``revoke_*`` helpers.
"""
from __future__ import annotations

import hashlib
import re
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from rest_framework import exceptions
from rest_framework.authentication import TokenAuthentication

TOKEN_EXPIRED_MESSAGE = "Token expired. Please sign in again."
LEGACY_DEVICE_LABEL = "Signed-in device"
UNKNOWN_DEVICE_LABEL = "Unknown device"
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]+")


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------
def token_ttl() -> timedelta | None:
    """Configured lifetime; ``AUTH_TOKEN_TTL_DAYS = 0`` / ``None`` disables expiry."""
    days = getattr(settings, "AUTH_TOKEN_TTL_DAYS", 30)
    if not days:
        return None
    return timedelta(days=float(days))


def _touch_interval() -> timedelta:
    return timedelta(seconds=int(getattr(settings, "AUTH_TOKEN_TOUCH_SECONDS", 300) or 0))


def _max_tokens_per_user() -> int:
    return int(getattr(settings, "AUTH_TOKENS_MAX_PER_USER", 20) or 0)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def token_digest(key: str) -> str:
    return hashlib.sha256((key or "").encode("utf-8")).hexdigest()


def _expiry_from(created_at) -> object | None:
    ttl = token_ttl()
    return created_at + ttl if ttl else None


def token_is_expired(token, *, now=None) -> bool:
    """``AuthToken`` (``expires_at`` / ``created_at``) or legacy DRF ``Token`` (``created``)."""
    now = now or timezone.now()
    expires_at = getattr(token, "expires_at", None)
    if expires_at is not None and expires_at <= now:
        return True
    ttl = token_ttl()
    created = getattr(token, "created_at", None) or getattr(token, "created", None)
    return bool(ttl and created and created < now - ttl)


def clean_device_label(raw) -> str:
    label = _CONTROL_CHARS.sub(" ", str(raw or "")).strip()
    return re.sub(r"\s+", " ", label)[:128]


def describe_user_agent(ua: str) -> str:
    """Short human label from a User-Agent ("Chrome on Android", "MeelMate app on iOS")."""
    ua = ua or ""
    low = ua.lower()
    if not low:
        return ""
    if "android" in low:
        os_name = "Android"
    elif "iphone" in low or "ipad" in low or "ios" in low or "cfnetwork" in low:
        os_name = "iOS"
    elif "windows" in low:
        os_name = "Windows"
    elif "mac os" in low or "macintosh" in low or "darwin" in low:
        os_name = "macOS"
    elif "linux" in low:
        os_name = "Linux"
    else:
        os_name = ""
    if "meelmate" in low or "okhttp" in low or "reactnative" in low or "cfnetwork" in low:
        app = "MeelMate app"
    elif "edg/" in low:
        app = "Edge"
    elif "opr/" in low or "opera" in low:
        app = "Opera"
    elif "firefox" in low:
        app = "Firefox"
    elif "chrome" in low or "crios" in low:
        app = "Chrome"
    elif "safari" in low:
        app = "Safari"
    elif "python" in low or "curl" in low or "httpie" in low or "postman" in low:
        app = "API client"
    else:
        app = "Browser"
    return f"{app} on {os_name}" if os_name else app


def device_label_from_request(request) -> tuple[str, str]:
    """(label, user_agent) for a login-style request: body ``device_name`` wins."""
    ua = ""
    meta = getattr(request, "META", None) or {}
    ua = str(meta.get("HTTP_USER_AGENT", "") or "")[:256]
    data = getattr(request, "data", None)
    name = ""
    if hasattr(data, "get"):
        name = clean_device_label(data.get("device_name"))
    return (name or describe_user_agent(ua) or UNKNOWN_DEVICE_LABEL), ua


# ---------------------------------------------------------------------------
# Mint / revoke
# ---------------------------------------------------------------------------
def issue_token(user, *, device_label: str = "", user_agent: str = ""):
    """New per-device ``AuthToken`` for ``user``; ``token.key`` holds the raw key (once)."""
    from apps.core.models import AuthToken

    now = timezone.now()
    key = secrets.token_hex(20)
    token = AuthToken.objects.create(
        user=user,
        digest=token_digest(key),
        key_prefix=key[:8],
        device_label=clean_device_label(device_label) or UNKNOWN_DEVICE_LABEL,
        user_agent=(user_agent or "")[:256],
        created_at=now,
        expires_at=_expiry_from(now),
    )
    token.key = key
    _enforce_token_cap(user, keep=token.pk)
    return token


def _enforce_token_cap(user, *, keep) -> None:
    cap = _max_tokens_per_user()
    if cap <= 0:
        return
    from django.db.models import F

    from apps.core.models import AuthToken

    ids = list(
        AuthToken.objects.filter(user=user)
        .order_by(F("last_used_at").desc(nulls_last=True), "-created_at")
        .values_list("pk", flat=True)
    )
    extra = [pk for pk in ids if pk != keep][cap - 1 :]
    if extra:
        AuthToken.objects.filter(pk__in=extra).delete()


def _delete_legacy_tokens(user_id) -> int:
    """Legacy one-per-user DRF keys are stale copies after ``core.0017`` — drop them on any
    revocation so a revoked key can never come back through :func:`_upgrade_legacy_token`."""
    try:
        from rest_framework.authtoken.models import Token
    except Exception:  # pragma: no cover - authtoken always installed today
        return 0
    deleted, _ = Token.objects.filter(user_id=user_id).delete()
    return deleted


def revoke_token(token) -> None:
    """Revoke one device (``AuthToken``) plus any stale legacy row of the same user."""
    user_id = token.user_id
    token.delete()
    _delete_legacy_tokens(user_id)


def revoke_all_tokens(user) -> int:
    """Sign ``user`` out on every device. Returns how many per-device tokens were revoked."""
    from apps.core.models import AuthToken

    deleted, _ = AuthToken.objects.filter(user_id=user.pk).delete()
    _delete_legacy_tokens(user.pk)
    return deleted


def purge_expired_tokens(*, now=None) -> dict:
    """Delete expired per-device tokens and legacy keys older than the TTL (nightly task)."""
    from apps.core.models import AuthToken

    now = now or timezone.now()
    expired, _ = AuthToken.objects.filter(expires_at__lte=now).delete()
    ttl = token_ttl()
    legacy = 0
    if ttl:
        expired += AuthToken.objects.filter(created_at__lt=now - ttl).delete()[0]
        try:
            from rest_framework.authtoken.models import Token

            legacy = Token.objects.filter(created__lt=now - ttl).delete()[0]
        except Exception:  # pragma: no cover
            legacy = 0
    return {"auth_tokens": expired, "legacy_tokens": legacy}


def _upgrade_legacy_token(key: str):
    """Legacy DRF key with no ``AuthToken`` copy → copy it (same key) and drop the old row."""
    from rest_framework.authtoken.models import Token

    from apps.core.models import AuthToken

    legacy = Token.objects.select_related("user").filter(key=key).first()
    if legacy is None:
        return None
    digest = token_digest(key)
    try:
        with transaction.atomic():
            token, _ = AuthToken.objects.get_or_create(
                digest=digest,
                defaults={
                    "user": legacy.user,
                    "key_prefix": key[:8],
                    "device_label": LEGACY_DEVICE_LABEL,
                    "created_at": legacy.created,
                    "expires_at": _expiry_from(legacy.created),
                },
            )
            Token.objects.filter(pk=legacy.pk).delete()
    except IntegrityError:  # concurrent upgrade of the same key
        token = AuthToken.objects.select_related("user").filter(digest=digest).first()
    return token


# ---------------------------------------------------------------------------
# DRF authentication class (REST_FRAMEWORK default)
# ---------------------------------------------------------------------------
class ExpiringTokenAuthentication(TokenAuthentication):
    """``Authorization: Token <key>`` → (user, AuthToken) with TTL enforcement."""

    keyword = "Token"

    def authenticate_credentials(self, key):
        from apps.core.models import AuthToken

        token = (
            AuthToken.objects.select_related("user", "user__tenant")
            .filter(digest=token_digest(key))
            .first()
        )
        if token is None:
            token = _upgrade_legacy_token(key)
        if token is None:
            raise exceptions.AuthenticationFailed(_("Invalid token."))
        user = token.user
        if not user.is_active:
            raise exceptions.AuthenticationFailed(_("User inactive or deleted."))
        now = timezone.now()
        if token_is_expired(token, now=now):
            token.delete()
            raise exceptions.AuthenticationFailed(TOKEN_EXPIRED_MESSAGE)
        if token.last_used_at is None or token.last_used_at <= now - _touch_interval():
            AuthToken.objects.filter(pk=token.pk).update(last_used_at=now)
            token.last_used_at = now
        return user, token
