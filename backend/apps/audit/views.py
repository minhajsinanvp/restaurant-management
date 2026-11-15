"""Audit log viewer (owner/manager) — docs/v2/types/audit.md § Viewer, § Shop viewer additions."""
from __future__ import annotations

from uuid import UUID

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.audit import selectors
from apps.audit.describe import describe_rows, payload_of
from apps.audit.models import AuditLog
from apps.core.exceptions import envelope, error_envelope
from apps.core.models import User
from apps.core.permissions import tenant_permission
from apps.core.roles import Cap, user_has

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


def page_window(q) -> tuple[int, int, int]:
    """(page, page_size, offset) from legacy ``?page=&page_size=`` or the shared
    ``?limit=&offset=`` (api-envelope.md). Raises ``PaginationError``."""
    from apps.core.pagination import page_params

    pp = page_params(q, default_limit=DEFAULT_PAGE_SIZE, max_limit=MAX_PAGE_SIZE)
    if pp is not None:
        page_size, offset = pp
        return offset // page_size + 1, page_size, offset
    page = _int(q.get("page"), 1)
    page_size = min(_int(q.get("page_size"), DEFAULT_PAGE_SIZE), MAX_PAGE_SIZE)
    return page, page_size, (page - 1) * page_size


@api_view(["GET"])
@permission_classes([tenant_permission(read=Cap.REPORTING_READ)])
def audit_logs(request):
    from apps.core.pagination import PaginationError, page_meta

    tenant = getattr(request, "tenant", None)
    rid = getattr(request, "request_id", None)
    if tenant is None:
        return _bad("tenant_required", "X-Tenant-Slug header required", rid)
    q = request.query_params
    try:
        start = selectors.parse_day(q.get("from"), "from")
        end = selectors.parse_day(q.get("to"), "to")
        kind = selectors.parse_kind(q.get("kind"))
        # Same dates and staff for the rows and for ``meta.counts``.
        base = selectors.in_days(
            AuditLog.objects.filter(tenant=tenant), selectors.tz_of(tenant), start, end
        )
        if not user_has(request.user, Cap.EXPENSES_SALARY):
            # Salary is owner only (expenses.md § Who may do what): no salary rows here either.
            base = base.exclude(action="staff.salary_set").exclude(action__startswith="payroll.").exclude(
                action__in=("expense.create", "expense.cancel"), payload__is_salary=True
            )
        actor = (q.get("actor") or "").strip()
        if actor:
            try:
                base = base.filter(actor_id=UUID(actor))
            except ValueError:
                return _bad("validation_error", "actor must be a user id", rid)
        action = (q.get("action") or "").strip()
        group = (q.get("group") or "").strip()
        qs = selectors.with_kind(selectors.with_group(selectors.with_action(base, action), group), kind)
        if not (kind or action or group):
            qs = selectors.hide_by_default(qs)
        page, page_size, offset = page_window(q)
    except (selectors.AuditFilterError, PaginationError) as exc:
        return _bad("validation_error", str(exc), rid)

    total = qs.count()
    rows = selectors.page_rows(qs.select_related("actor"), offset, page_size)
    plain, look = describe_rows(rows)
    data = [{**_row(r, look), **p} for r, p in zip(rows, plain)]
    actions = sorted(
        AuditLog.objects.filter(tenant=tenant).order_by().values_list("action", flat=True).distinct()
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
                "counts": selectors.counts(base),
                "currency_code": tenant.currency_code,
                "pagination": page_meta(limit=page_size, offset=offset, count=total),
            },
        )
    )


def user_ref(user: User | None) -> dict | None:
    if user is None:
        return None
    return {"id": str(user.id), "name": user.login_name or user.email, "role": user.role}


def _row(row: AuditLog, look) -> dict:
    return {
        "id": str(row.id),
        "created_at": row.created_at.isoformat(),
        "action": row.action,
        "actor": user_ref(row.actor),
        "approver": user_ref(look.user(row, payload_of(row).get("approved_by"))),
        "object_type": row.object_type,
        "object_id": row.object_id,
        "request_id": row.request_id,
        "payload": row.payload or {},
    }
