from __future__ import annotations

from typing import Any

from apps.audit.models import AuditLog
from apps.core.models import Tenant, User


def record_audit(
    *,
    action: str,
    tenant: Tenant | None = None,
    actor: User | None = None,
    object_type: str = "",
    object_id: str = "",
    request_id: str = "",
    payload: dict[str, Any] | None = None,
) -> AuditLog:
    return AuditLog.objects.create(
        action=action,
        tenant=tenant,
        actor=actor,
        object_type=object_type,
        object_id=object_id,
        request_id=request_id or "",
        payload=payload or {},
    )
