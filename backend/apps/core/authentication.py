"""Staff token auth with a server-side TTL — see docs/v2/types/pos-permissions.md.

DRF's stock ``TokenAuthentication`` never expires keys. ``ExpiringTokenAuthentication``
rejects (401) and deletes a key older than ``AUTH_TOKEN_TTL_DAYS`` (settings, default 30).
Always mint tokens through :func:`issue_token` so an expired key is rotated on login.
"""
from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.utils import timezone
from rest_framework import exceptions
from rest_framework.authentication import TokenAuthentication
from rest_framework.authtoken.models import Token

TOKEN_EXPIRED_MESSAGE = "Token expired. Please sign in again."


def token_ttl() -> timedelta | None:
    """Configured lifetime; ``AUTH_TOKEN_TTL_DAYS = 0`` / ``None`` disables expiry."""
    days = getattr(settings, "AUTH_TOKEN_TTL_DAYS", 30)
    if not days:
        return None
    return timedelta(days=float(days))


def token_is_expired(token: Token) -> bool:
    ttl = token_ttl()
    if ttl is None:
        return False
    return token.created < timezone.now() - ttl


def issue_token(user) -> Token:
    """Return the user's live token, replacing it when expired."""
    token, created = Token.objects.get_or_create(user=user)
    if not created and token_is_expired(token):
        token.delete()
        token = Token.objects.create(user=user)
    return token


class ExpiringTokenAuthentication(TokenAuthentication):
    """``Authorization: Token <key>`` with TTL enforcement."""

    def authenticate_credentials(self, key):
        user, token = super().authenticate_credentials(key)
        if token_is_expired(token):
            token.delete()
            raise exceptions.AuthenticationFailed(TOKEN_EXPIRED_MESSAGE)
        return user, token
