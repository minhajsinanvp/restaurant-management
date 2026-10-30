"""Superadmin Activity — every shop's audit log as plain rows, also for shops whose Audit
log module is off (the log is always written). docs/v2/types/audit.md § Superadmin Activity."""
from __future__ import annotations

from uuid import UUID

from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.audit import selectors
from apps.audit.describe import Lookups, describe, payload_of
from apps.audit.models import AuditLog
from apps.audit.views import page_window, user_ref
from apps.core.exceptions import envelope, error_envelope
from apps.core.models import PlanFeature, Tenant, User
from apps.core.permissions import IsPlatformSuperuser

#: The shop's Audit log module (``apps.core.module_gates.AUDIT``): on = the shop sees
#: Admin → Audit log itself.
AUDIT_MODULE = "reports.audit"


def _bad(message: str, rid, field: str | None = None):
    return Response(
        error_envelope(
            code="validation_error",
            message=message,
            details={field: [message]} if field else None,
            request_id=rid,
        ),
        status=status.HTTP_400_BAD_REQUEST,
    )


def _uuid(raw: str, field: str) -> UUID:
    try:
        return UUID(raw)
    except ValueError:
        raise selectors.AuditFilterError(f"{field} must be an id") from None


@api_view(["GET"])
@permission_classes([IsPlatformSuperuser])
def ops_activity(request):
    from apps.core.pagination import PaginationError, page_meta
    from apps.core.services import PLATFORM_SLUGS

    rid = getattr(request, "request_id", None)
    q = request.query_params
    field = None
    try:
        field = "shop"
        shop = None
        raw_shop = (q.get("shop") or "").strip()
        if raw_shop:
            shop = Tenant.objects.filter(pk=_uuid(raw_shop, "shop")).first()
            if shop is None:
                raise selectors.AuditFilterError("No shop with this id")
        tz = selectors.tz_of(shop)
        field = "from"
        start = selectors.parse_day(q.get("from"), "from")
        field = "to"
        end = selectors.parse_day(q.get("to"), "to")
        if start is None and end is None:
            start = end = timezone.now().astimezone(tz).date()
        if start is not None and end is not None and start > end:
            raise selectors.AuditFilterError("from must be on or before to")
        field = "kind"
        kind = selectors.parse_kind(q.get("kind"))
        field = "actor"
        actor = None
        raw_actor = (q.get("actor") or "").strip()
        if raw_actor:
            if shop is None:
                raise selectors.AuditFilterError("actor needs shop")
            actor = User.objects.filter(pk=_uuid(raw_actor, "actor"), tenant=shop).first()
            if actor is None:
                raise selectors.AuditFilterError("No staff member with this id in this shop")
        field = None
        page, page_size, offset = page_window(q)
    except (selectors.AuditFilterError, PaginationError) as exc:
        return _bad(str(exc), rid, field)

    base = AuditLog.objects.all()
    if shop is not None:
        base = base.filter(tenant=shop)
    base = selectors.in_days(base, tz, start, end)
    if actor is not None:
        base = base.filter(actor=actor)
    qs = selectors.with_kind(base, kind) if kind else selectors.hide_by_default(base)

    total = qs.count()
    rows = selectors.page_rows(qs.select_related("actor", "tenant"), offset, page_size)
    look_count, look_rows = selectors.needs_look(base)
    # One lookup for the page and the "Needs a look" cards.
    seen = {r.id for r in rows}
    look = Lookups(rows + [r for r in look_rows if r.id not in seen])
    visible = set(
        PlanFeature.objects.filter(feature_key=AUDIT_MODULE, enabled=True).values_list("plan_id", flat=True)
    )

    meta = {
        "page": page,
        "page_size": page_size,
        "total": total,
        "pagination": page_meta(limit=page_size, offset=offset, count=total),
        "counts": selectors.counts(base),
        "needs_look": {
            "count": look_count,
            "rows": [_row(r, look, visible) for r in look_rows],
        },
        "shops": [
            {"id": str(t["id"]), "name": t["name"], "slug": t["slug"], "audit_visible": t["plan_id"] in visible}
            for t in Tenant.objects.exclude(slug__in=PLATFORM_SLUGS)
            .order_by("name", "slug")
            .values("id", "name", "slug", "plan_id")
        ],
    }
    if shop is not None:
        from apps.core.staff_services import list_staff

        meta["staff"] = [user_ref(u) for u in list_staff(tenant=shop)]
    return Response(
        envelope(data=[_row(r, look, visible) for r in rows], request_id=rid, meta=meta)
    )


def _shop_ref(row: AuditLog, visible: set) -> dict | None:
    tenant = row.tenant
    if tenant is None:
        if row.action == "tenant.delete":
            # The shop is gone: its name and code live on in the row.
            p = payload_of(row)
            return {
                "id": row.object_id,
                "name": str(p.get("name") or ""),
                "slug": str(p.get("slug") or ""),
                "currency_code": None,
                "audit_visible": None,
                "timezone": None,
            }
        if row.action.startswith("ops."):
            return None  # platform rows (device profiles, unclaimed devices)
        # A deleted shop's older rows lose their tenant (SET_NULL).
        return {
            "id": None,
            "name": "Deleted shop",
            "slug": "",
            "currency_code": None,
            "audit_visible": None,
            "timezone": None,
        }
    return {
        "id": str(tenant.id),
        "name": tenant.name,
        "slug": tenant.slug,
        "currency_code": tenant.currency_code,
        "audit_visible": tenant.plan_id in visible,
        "timezone": tenant.timezone or selectors.DEFAULT_TZ,
    }


def _row(row: AuditLog, look: Lookups, visible: set) -> dict:
    return {
        "id": str(row.id),
        "created_at": row.created_at.isoformat(),
        **describe(row, look),
        "shop": _shop_ref(row, visible),
        "actor": user_ref(row.actor),
        "approver": user_ref(look.user(row, payload_of(row).get("approved_by"))),
        "technical": {
            "action": row.action,
            "object_type": row.object_type,
            "object_id": row.object_id,
            "request_id": row.request_id,
            "payload": row.payload or {},
        },
    }
