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


def request_actor(request) -> User | None:
    """The signed-in user of a request (as ``audit_request`` records it), else ``None``. A
    MeelMate staff member acting in a shop stays themselves; the viewer shows "MeelMate"."""
    user = getattr(request, "user", None) if request is not None else None
    return user if isinstance(user, User) and user.is_authenticated else None


LOGIN_ACTION = "auth.login"


def audit_login(*, user: User, device: str, request_id: str = "") -> AuditLog:
    """``auth.login`` for a password sign-in (audit.md § New actions). ``new_device``: the
    person signed in before (an earlier ``auth.login`` row) but never on this device label,
    so the first logged sign-in is never "new"."""
    earlier = AuditLog.objects.filter(tenant_id=user.tenant_id, actor=user, action=LOGIN_ACTION)
    new_device = earlier.exists() and not earlier.filter(payload__device=device).exists()
    return record_audit(
        action=LOGIN_ACTION,
        tenant=user.tenant,
        actor=user,
        object_type="User",
        object_id=str(user.id),
        request_id=request_id,
        payload={"device": device, "new_device": new_device},
    )


def snapshot(obj, fields: tuple[str, ...] | list[str]) -> dict[str, str]:
    """Stringified field values for before/after diffs (FKs as ``<field>_id``)."""
    out: dict[str, str] = {}
    for f in fields:
        val = getattr(obj, f, None)
        out[f] = "" if val is None else str(val)
    return out


def audit_request(
    request,
    *,
    action: str,
    object_type: str = "",
    object_id: str = "",
    payload: dict[str, Any] | None = None,
    before: dict[str, str] | None = None,
    after: dict[str, str] | None = None,
    approver: User | None = None,
    only_if_changed: bool = False,
) -> AuditLog | None:
    """
    Record an audit row from a DRF request (tenant, actor and request_id taken from it).

    With ``before``/``after`` only changed keys are stored; ``only_if_changed`` skips the
    row when nothing changed. Contract: docs/v2/types/audit.md.
    """
    data: dict[str, Any] = dict(payload or {})
    if before is not None and after is not None:
        changed = [k for k in after if before.get(k) != after.get(k)]
        if only_if_changed and not changed:
            return None
        data["changed"] = changed
        data["before"] = {k: before.get(k, "") for k in changed}
        data["after"] = {k: after[k] for k in changed}
    if approver is not None:
        data["approved_by"] = str(approver.id)
    actor = request_actor(request)
    return record_audit(
        action=action,
        tenant=getattr(request, "tenant", None) or getattr(actor, "tenant", None),
        actor=actor,
        object_type=object_type,
        object_id=str(object_id or ""),
        request_id=getattr(request, "request_id", "") or "",
        payload=data,
    )
