"""Shop-scoped print-agent developer tokens (independent of staff login)."""
from __future__ import annotations

import secrets

from django.utils import timezone

from apps.core.models import Tenant


class PrintAgentTokenLocked(ValueError):
    """Raised when rotate is attempted while token is confirmed."""


def new_print_agent_token() -> str:
    return secrets.token_hex(32)


def ensure_print_agent_token(tenant: Tenant) -> str:
    if tenant.print_agent_token:
        return tenant.print_agent_token
    tenant.print_agent_token = new_print_agent_token()
    tenant.save(update_fields=["print_agent_token"])
    return tenant.print_agent_token


def rotate_print_agent_token(tenant: Tenant, *, force: bool = False) -> str:
    if tenant.print_agent_confirmed_at and not force:
        raise PrintAgentTokenLocked(
            "Print token is confirmed for a built cafe app. "
            "Republish first if you really need a new token."
        )
    tenant.print_agent_token = new_print_agent_token()
    tenant.print_agent_confirmed_at = None
    tenant.save(update_fields=["print_agent_token", "print_agent_confirmed_at"])
    return tenant.print_agent_token


def confirm_print_agent_token(tenant: Tenant) -> str:
    token = ensure_print_agent_token(tenant)
    if not tenant.print_agent_confirmed_at:
        tenant.print_agent_confirmed_at = timezone.now()
        tenant.save(update_fields=["print_agent_confirmed_at"])
    return token


def republish_print_agent_token(tenant: Tenant) -> None:
    """Unlock confirmed token so ops can rotate and rebuild the cafe app."""
    if tenant.print_agent_confirmed_at is None:
        return
    tenant.print_agent_confirmed_at = None
    tenant.save(update_fields=["print_agent_confirmed_at"])
