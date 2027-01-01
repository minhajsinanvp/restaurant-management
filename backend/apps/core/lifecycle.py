"""Tenant lifecycle enforcement — docs/v2/types/tenant-lifecycle.md.

* ``suspended`` → 403 ``tenant_suspended`` on everything except ``SUSPENDED_ALLOWED_ENDPOINTS``
  (login / handoff redeem are public and check it themselves).
* trial ended (``expired``, or ``trial`` past ``trial_ends_at``) → read-only: safe methods pass,
  writes get 403 ``subscription_expired`` unless the URL name is in ``READ_ONLY_ALLOWED_WRITES``.

Kept free of ``rest_framework.views`` imports (loaded from the default permission class).
"""
from __future__ import annotations

from django.utils import timezone
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import SAFE_METHODS

MODE_FULL = "full"
MODE_READ_ONLY = "read_only"
MODE_SUSPENDED = "suspended"

REASON_TRIAL_ENDED = "trial_ended"
REASON_SUBSCRIPTION_EXPIRED = "subscription_expired"
REASON_SUSPENDED = "suspended"

#: Still allowed for a suspended shop (signed-in devices can learn why and sign out).
SUSPENDED_ALLOWED_ENDPOINTS: frozenset[str] = frozenset(
    {"auth-logout", "auth-logout-all", "auth-me"}
)

#: Writes still allowed in read-only mode: sign-out/security, close out the day, print.
READ_ONLY_ALLOWED_WRITES: frozenset[str] = frozenset(
    {
        "auth-logout",
        "auth-logout-all",
        "auth-password",
        "auth-device-detail",
        "auth-handoff",
        "auth-manager-approval",
        "staff-devices",
        "staff-device-detail",
        "cashdesk-close",
        "shifts-clock-out",
        "billing-receipt-print",
        "billing-invoice-reprint",
        "billing-credit-note-reprint",
        "print-jobs-ack",
        "print-agent-heartbeat",
        # 1.2.7: support needs the log most when a shop is stuck; paper rolls and reprints are
        # hardware / already-billed actions, never new sales.
        "print-agent-log",
        "print-agent-reprint-event",
        "print-agent-new-roll",
        "print-agent-self-new-roll",
        "print-jobs-retry",
        "print-jobs-reprint",
        "print-jobs-retry-bulk",
        "print-drawer-open",
    }
)


class TenantSuspended(PermissionDenied):
    default_detail = "This shop is suspended. Contact MeelMate support to restore access."
    default_code = "tenant_suspended"


class SubscriptionExpired(PermissionDenied):
    default_detail = (
        "Your MeelMate trial or subscription has ended. "
        "The shop is read-only until it is renewed."
    )
    default_code = "subscription_expired"


def tenant_access(tenant, *, now=None) -> tuple[str, str | None]:
    """(mode, reason) for a shop — see the table in tenant-lifecycle.md."""
    from apps.core.models import Tenant

    status = getattr(tenant, "status", Tenant.Status.ACTIVE)
    if status == Tenant.Status.SUSPENDED:
        return MODE_SUSPENDED, REASON_SUSPENDED
    if status == Tenant.Status.EXPIRED:
        return MODE_READ_ONLY, REASON_SUBSCRIPTION_EXPIRED
    if status == Tenant.Status.TRIAL:
        ends = getattr(tenant, "trial_ends_at", None)
        if ends is not None and ends <= (now or timezone.now()):
            return MODE_READ_ONLY, REASON_TRIAL_ENDED
    return MODE_FULL, None


def tenant_access_payload(tenant) -> dict:
    """``access`` block for ``GET /auth/me/``."""
    from rest_framework.fields import DateTimeField

    mode, reason = tenant_access(tenant)
    ends = getattr(tenant, "trial_ends_at", None)
    return {
        "mode": mode,
        "reason": reason,
        # Same format as ``tenant.trial_ends_at`` in the serializer.
        "trial_ends_at": DateTimeField().to_representation(ends) if ends else None,
    }


def _url_name(request) -> str | None:
    match = getattr(request, "resolver_match", None)
    return getattr(match, "url_name", None)


def enforce_tenant_lifecycle(request, tenant) -> None:
    """Raise ``TenantSuspended`` / ``SubscriptionExpired`` when the call is not allowed."""
    if tenant is None:
        return
    mode, _ = tenant_access(tenant)
    if mode == MODE_FULL:
        return
    name = _url_name(request)
    if mode == MODE_SUSPENDED:
        if name in SUSPENDED_ALLOWED_ENDPOINTS:
            return
        raise TenantSuspended()
    if request.method in SAFE_METHODS or name in READ_ONLY_ALLOWED_WRITES:
        return
    raise SubscriptionExpired()
