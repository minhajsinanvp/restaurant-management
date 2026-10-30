"""Audit log viewer (owner/manager) — docs/v2/types/audit.md."""
from __future__ import annotations

from datetime import date, datetime, time
from uuid import UUID
from zoneinfo import ZoneInfo

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.audit.models import AuditLog
from apps.core.exceptions import envelope, error_envelope
from apps.core.models import User
from apps.core.permissions import tenant_permission
from apps.core.roles import Cap

DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 200


def _bad(code: str, message: str, rid):
    return Response(
        error_envelope(code=code, message=message, request_id=rid),
        status=status.HTTP_400_BAD_REQUEST,
    )


def _int(raw, default: int) -> int:
    try:
        return max(1, int(raw))
    except (TypeError, ValueError):
        return default


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.REPORTING_READ)])
def audit_logs(request):
    tenant = getattr(request, "tenant", None)
    rid = getattr(request, "request_id", None)
    if tenant is None:
        return _bad("tenant_required", "X-Tenant-Slug header required", rid)
    tz = ZoneInfo(tenant.timezone or "Asia/Kolkata")
    qs = AuditLog.objects.filter(tenant=tenant).select_related("actor")

    q = request.query_params
    try:
        if q.get("from"):
            d = date.fromisoformat(q["from"])
            qs = qs.filter(created_at__gte=datetime.combine(d, time.min, tzinfo=tz))
        if q.get("to"):
            d = date.fromisoformat(q["to"])
            qs = qs.filter(created_at__lte=datetime.combine(d, time.max, tzinfo=tz))
    except ValueError:
        return _bad("validation_error", "from/to must be YYYY-MM-DD", rid)

    action = (q.get("action") or "").strip()
    if action:
        # Exact action, or a family prefix: "order" matches order.cancel, order.line.void.
        from django.db.models import Q

        qs = qs.filter(Q(action=action) | Q(action__startswith=action.rstrip(".") + "."))
    group = (q.get("group") or "").strip()
    if group:
        # A named set of actions (audit.md § Voids group): ?group=voids.
        from apps.audit.groups import ACTION_GROUPS

        if group not in ACTION_GROUPS:
            return _bad("validation_error", f"group must be one of: {', '.join(ACTION_GROUPS)}", rid)
        qs = qs.filter(action__in=ACTION_GROUPS[group])
    actor = (q.get("actor") or "").strip()
    if actor:
        try:
            qs = qs.filter(actor_id=UUID(actor))
        except ValueError:
            return _bad("validation_error", "actor must be a user id", rid)

    # Legacy ?page=&page_size= (admin audit page) or the shared ?limit=&offset= (api-envelope.md).
    from apps.core.pagination import PaginationError, page_meta, page_params

    try:
        pp = page_params(q, default_limit=DEFAULT_PAGE_SIZE, max_limit=MAX_PAGE_SIZE)
    except PaginationError as exc:
        return _bad("validation_error", str(exc), rid)
    if pp is not None:
        page_size, offset = pp
        page = offset // page_size + 1
    else:
        page = _int(q.get("page"), 1)
        page_size = min(_int(q.get("page_size"), DEFAULT_PAGE_SIZE), MAX_PAGE_SIZE)
        offset = (page - 1) * page_size
    total = qs.count()
    rows = list(qs.order_by("-created_at")[offset : offset + page_size])

    approver_ids = set()
    for row in rows:
        aid = (row.payload or {}).get("approved_by")
        if aid:
            approver_ids.add(str(aid))
    approvers = {
        str(u.id): u
        for u in User.objects.filter(tenant=tenant, pk__in=[a for a in approver_ids if _is_uuid(a)])
    }

    data = [_row(r, approvers) for r in rows]
    actions = sorted(
        AuditLog.objects.filter(tenant=tenant).values_list("action", flat=True).distinct()
    )
    return Response(
        envelope(
            data=data,
            request_id=rid,
            meta={
                "page": page,
                "page_size": page_size,
                "total": total,
                "actions": actions,
                "pagination": page_meta(limit=page_size, offset=offset, count=total),
            },
        )
    )


def _is_uuid(raw: str) -> bool:
    try:
        UUID(raw)
        return True
    except ValueError:
        return False


def _user_ref(user: User | None) -> dict | None:
    if user is None:
        return None
    return {"id": str(user.id), "name": user.login_name or user.email, "role": user.role}


def _row(row: AuditLog, approvers: dict) -> dict:
    aid = str((row.payload or {}).get("approved_by") or "")
    approver = approvers.get(aid)
    return {
        "id": str(row.id),
        "created_at": row.created_at.isoformat(),
        "action": row.action,
        "actor": _user_ref(row.actor),
        "approver": _user_ref(approver),
        "object_type": row.object_type,
        "object_id": row.object_id,
        "request_id": row.request_id,
        "payload": row.payload or {},
    }
