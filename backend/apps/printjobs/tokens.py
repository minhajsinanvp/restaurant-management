"""Shop-scoped print-agent developer tokens (independent of staff login)."""
from __future__ import annotations

import secrets

from apps.core.models import Tenant


def new_print_agent_token() -> str:
    return secrets.token_hex(32)


def ensure_print_agent_token(tenant: Tenant) -> str:
    if tenant.print_agent_token:
        return tenant.print_agent_token
    tenant.print_agent_token = new_print_agent_token()
    tenant.save(update_fields=["print_agent_token"])
    return tenant.print_agent_token


def rotate_print_agent_token(tenant: Tenant) -> str:
    tenant.print_agent_token = new_print_agent_token()
    tenant.save(update_fields=["print_agent_token"])
    return tenant.print_agent_token
