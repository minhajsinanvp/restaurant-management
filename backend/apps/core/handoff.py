"""One-time login handoff codes (contract: docs/v2/types/auth.md § Session handoff).

Moves a signed-in staff session to another surface (POS / Admin / KDS) or to the cafe
subdomain without ever putting the auth token in a URL:

1. Source (authenticated) → ``POST /auth/handoff/ {surface}`` → random one-time ``code``.
2. Browser navigates to ``<origin>/<surface>/login#mmcode=<code>``.
3. Target login page → ``POST /auth/handoff/redeem/ {code, surface}`` (anonymous) →
   ``{token, user}`` like ``/auth/login/``.

Codes live only in the cache (Redis in production — locmem is per-process), keyed by a
SHA-256 of the code, 60 s TTL, single use (``cache.delete`` return value decides the
winner when two redeems race), and bound to shop + surface.

Browser binding (login-CSRF defence): the source browser generates a random
``binding`` nonce, keeps it in a short-lived cookie on the MeelMate base domain and
sends it with the create call; redeem must present the same nonce. A code minted by
an attacker for their own account is useless in a victim's browser, which does not
hold the attacker's nonce.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid

from django.core.cache import cache

from apps.core.models import Branch, Tenant, User
from apps.core.roles import MANAGERS

HANDOFF_TTL_SECONDS = 60
SURFACES = frozenset({"pos", "admin", "kds"})
_KEY = "mm:handoff:{}"


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _key(code: str) -> str:
    return _KEY.format(_sha(code))


def _valid_binding(binding: str | None) -> bool:
    return isinstance(binding, str) and 16 <= len(binding) <= 128


def surface_allowed(role: str | None, surface: str) -> bool:
    """Admin → owner/manager only; kitchen accounts → KDS only. Mirrors web ``lib/roles.ts``."""
    role = (role or "").strip().lower()
    if surface not in SURFACES:
        return False
    if surface == "admin":
        return role in MANAGERS
    if role == User.Role.KITCHEN:
        return surface == "kds"
    return True


def issue_handoff_code(
    *, user: User, surface: str, binding: str, branch_id: str | None = None
) -> str:
    if surface not in SURFACES:
        raise ValueError("surface must be pos, admin or kds")
    if not _valid_binding(binding):
        raise ValueError("binding must be 16-128 characters")
    if not surface_allowed(user.role, surface):
        raise PermissionError("This account cannot open that surface")
    branch = None
    try:
        branch_uuid = uuid.UUID(str(branch_id)) if branch_id else None
    except ValueError:
        branch_uuid = None
    if branch_uuid:
        branch = Branch.objects.filter(tenant_id=user.tenant_id, pk=branch_uuid).values_list("pk", flat=True).first()
    code = secrets.token_urlsafe(32)  # 256 bits
    cache.set(
        _key(code),
        {
            "user_id": str(user.pk),
            "tenant_id": str(user.tenant_id),
            "surface": surface,
            "binding": _sha(binding),
            "branch_id": str(branch) if branch else None,
        },
        HANDOFF_TTL_SECONDS,
    )
    return code


def redeem_handoff_code(
    *, code: str, tenant: Tenant, surface: str, binding: str | None
) -> tuple[User, str | None] | None:
    """
    Consume ``code`` (always, even when the checks below fail) and return
    ``(user, branch_id)`` or ``None`` for wrong / expired / used / foreign-shop codes.
    """
    code = (code or "").strip()
    if not code or len(code) > 128:
        return None
    key = _key(code)
    data = cache.get(key)
    if not data or not cache.delete(key):
        return None
    if data.get("tenant_id") != str(tenant.id) or data.get("surface") != surface:
        return None
    if not _valid_binding(binding) or not hmac.compare_digest(
        data.get("binding") or "", _sha(binding)
    ):
        return None
    user = User.objects.filter(pk=data.get("user_id"), tenant=tenant, is_active=True).first()
    if user is None or not surface_allowed(user.role, surface):
        return None
    return user, data.get("branch_id")
