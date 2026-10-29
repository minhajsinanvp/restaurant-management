"""API permission classes — tenant membership, role matrix, platform ops.

Rules (docs/v2/types/pos-permissions.md):

* ``IsTenantMember`` is the REST_FRAMEWORK default. A request passes only when the
  shop is resolved (host subdomain / ``X-Tenant-Slug``), the caller is an active,
  token-authenticated ``User`` (never the print agent) and ``user.tenant_id ==
  request.tenant.id``.
* ``tenant_permission(read=..., write=...)`` adds a role check from
  ``apps.core.roles.ROLE_MATRIX`` on top of membership.
* Only the views named in ``PUBLIC_ENDPOINTS`` may use ``AllowAny``
  (enforced by ``apps.core.tests.test_tenant_isolation``).
* Ops (superadmin) views use ``IsPlatformSuperuser``.
* Print-agent endpoints use ``IsTenantMemberOrPrintAgent``.
* Tenant lifecycle (docs/v2/types/tenant-lifecycle.md): after membership, a suspended shop
  gets 403 ``tenant_suspended`` and a shop whose trial/subscription ended is read-only
  (403 ``subscription_expired`` on writes) — ``apps.core.lifecycle``.
"""
from __future__ import annotations

from rest_framework.permissions import SAFE_METHODS, BasePermission

from apps.core.api_errors import (
    RoleForbidden,
    StaffLoginRequired,
    TenantMismatch,
    TenantRequired,
)
from apps.core.lifecycle import enforce_tenant_lifecycle
from apps.core.models import User
from apps.core.roles import ROLE_MATRIX, Cap, role_has

# URL names that are intentionally anonymous. Anything else must authenticate.
PUBLIC_ENDPOINTS: frozenset[str] = frozenset(
    {
        "health",
        "health-ready",
        "auth-login",
        "auth-handoff-redeem",
        "ops-login",
        "public-shop-resolve",
        "public-enquiry-create",
        "public-shop-page",
    }
)


def _is_print_agent(user) -> bool:
    return bool(getattr(user, "is_print_agent", False))


def _real_user(request):
    """Authenticated, active ``User`` or ``None``. Raises for the print agent."""
    user = getattr(request, "user", None)
    if user is None or not getattr(user, "is_authenticated", False):
        return None
    if _is_print_agent(user) or not isinstance(user, User):
        raise StaffLoginRequired()
    if not user.is_active:
        return None
    return user


class IsAuthenticatedUser(BasePermission):
    """
    Real staff ``User`` (not the print agent). When a shop is resolved the user must
    belong to it; with no shop context (e.g. ops superuser) membership is not checked.
    Used by ``auth/me``, ``auth/logout``, ``auth/password``, ``auth/devices``. The user's own
    shop lifecycle applies (``auth/me`` + logout stay open for a suspended shop).
    """

    def has_permission(self, request, view) -> bool:
        user = _real_user(request)
        if user is None:
            return False
        tenant = getattr(request, "tenant", None)
        if tenant is not None and user.tenant_id != tenant.id:
            raise TenantMismatch()
        enforce_tenant_lifecycle(request, tenant or getattr(user, "tenant", None))
        return True


class IsTenantMember(BasePermission):
    """Default permission: active staff user of the resolved shop."""

    #: capability for safe methods / unsafe methods (None = membership only)
    read_cap: str | None = None
    write_cap: str | None = None

    def has_permission(self, request, view) -> bool:
        user = _real_user(request)
        if user is None:
            return False  # DRF → 401 not_authenticated
        tenant = getattr(request, "tenant", None)
        if tenant is None:
            raise TenantRequired()
        if user.tenant_id != tenant.id:
            raise TenantMismatch()
        enforce_tenant_lifecycle(request, tenant)
        cap = self.read_cap if request.method in SAFE_METHODS else self.write_cap
        if cap is not None and not role_has(user.role, cap):
            raise RoleForbidden()
        return True


def tenant_permission(*, read: str | None = None, write: str | None = None) -> type[IsTenantMember]:
    """
    Membership + role capability. ``read`` applies to GET/HEAD/OPTIONS, ``write`` to
    everything else; ``None`` means "any member". Caps come from ``apps.core.roles.Cap``.
    """
    for cap in (read, write):
        if cap is not None and cap not in ROLE_MATRIX:
            raise ValueError(f"Unknown capability {cap!r}; add it to ROLE_MATRIX")
    name = f"TenantPermission[{read or '-'}|{write or '-'}]"
    return type(name, (IsTenantMember,), {"read_cap": read, "write_cap": write})


class IsTenantMemberOrPrintAgent(BasePermission):
    """
    Print-job agent endpoints only (poll / ack / heartbeat). The print agent is
    authenticated against its own shop token (``PrintAgentTokenAuthentication``
    already rejects a slug that does not match the token's shop); staff must be
    floor-service members of the shop.
    """

    staff_cap = Cap.PRINT_JOBS

    def has_permission(self, request, view) -> bool:
        user = getattr(request, "user", None)
        if user is None or not getattr(user, "is_authenticated", False):
            return False
        tenant = getattr(request, "tenant", None)
        if _is_print_agent(user):
            if tenant is None or getattr(user, "tenant", None) is None:
                raise TenantRequired()
            if user.tenant.id != tenant.id:
                raise TenantMismatch()
            enforce_tenant_lifecycle(request, tenant)
            return True
        perm = tenant_permission(read=self.staff_cap, write=self.staff_cap)()
        return perm.has_permission(request, view)


class IsPlatformSuperuser(BasePermission):
    """MeelMate ops — Django superuser token, no shop slug."""

    message = "Platform superuser required."

    def has_permission(self, request, view) -> bool:
        user = getattr(request, "user", None)
        return bool(
            isinstance(user, User)
            and user.is_authenticated
            and user.is_active
            and user.is_superuser
        )


class HasPlanFeature(BasePermission):
    """
    The single module gate (plan-modules.md § Server gating map). Reads
    ``view.required_feature``: a key, a tuple of keys (all needed), a dict by HTTP method
    (``"GET"`` … / ``"read"`` / ``"write"`` / ``"*"``) or a callable ``(request) -> spec``
    (``apps.core.module_gates.resolve_spec``). A switch that is off raises
    ``ModuleDisabled`` → 403 ``feature_disabled`` with ``details.module``.

    Most endpoints get it from ``apps.core.module_gates.ROUTE_MODULES`` (installed by
    ``config/urls.py``); a class-based view may also declare it:

        required_feature = "billing.pos"
        permission_classes = [IsTenantMember, HasPlanFeature]

    Put it after the membership / role classes. Platform ops endpoints are never gated.
    """

    message = "This module is turned off for this shop."

    def has_permission(self, request, view) -> bool:
        from apps.core.module_gates import require_module, resolve_spec

        keys = resolve_spec(getattr(view, "required_feature", None), request)
        if not keys:
            return True
        tenant = getattr(request, "tenant", None)
        if tenant is None:
            return False
        require_module(tenant, *keys)
        return True
