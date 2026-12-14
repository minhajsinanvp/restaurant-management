"""PrintAgent shop-token auth — see docs/v2/types/print-jobs.md."""
from __future__ import annotations

import hmac

from django.utils.translation import gettext_lazy as _
from rest_framework import authentication, exceptions

from apps.core.models import Tenant


class PrintAgentPrincipal:
    """Authenticated cafe print agent (not a User)."""

    is_authenticated = True
    is_anonymous = False
    is_staff = False
    is_active = True
    is_print_agent = True

    def __init__(self, tenant: Tenant):
        self.tenant = tenant
        self.pk = None
        self.id = None

    def __str__(self) -> str:
        return f"PrintAgent<{self.tenant.slug}>"


class PrintAgentTokenAuthentication(authentication.BaseAuthentication):
    """
    Authorization: PrintAgent <tenant.print_agent_token>

    Stable shop secret — unaffected by staff password / DRF Token churn.
    """

    keyword = "PrintAgent"

    def authenticate_header(self, request):
        # Makes DRF answer 401 (not 403) when no credentials are sent.
        return self.keyword

    def authenticate(self, request):
        auth = authentication.get_authorization_header(request).split()
        if not auth or auth[0].lower() != self.keyword.lower().encode():
            return None
        if len(auth) == 1:
            raise exceptions.AuthenticationFailed(
                _("Invalid PrintAgent header. No credentials provided.")
            )
        if len(auth) > 2:
            raise exceptions.AuthenticationFailed(
                _("Invalid PrintAgent header. Token string should not contain spaces.")
            )
        try:
            key = auth[1].decode()
        except UnicodeError as exc:
            raise exceptions.AuthenticationFailed(
                _("Invalid PrintAgent token encoding.")
            ) from exc

        header_tenant = getattr(request, "tenant", None)
        # The shop from Host / X-Tenant-Slug is already loaded (with its token): when it holds
        # this token, skip the second lookup (call audit 2026-12-12, print-jobs.md § Idle answer).
        own = getattr(header_tenant, "print_agent_token", None) if header_tenant else None
        if own and hmac.compare_digest(own.encode(), key.encode()):
            return (PrintAgentPrincipal(header_tenant), key)

        try:
            tenant = Tenant.objects.get(print_agent_token=key)
        except Tenant.DoesNotExist as exc:
            raise exceptions.AuthenticationFailed(
                _("Invalid print agent token.")
            ) from exc

        if header_tenant is not None and header_tenant.id != tenant.id:
            raise exceptions.AuthenticationFailed(
                _("Print agent token does not match X-Tenant-Slug.")
            )
        if header_tenant is None:
            request.tenant = tenant

        return (PrintAgentPrincipal(tenant), key)
