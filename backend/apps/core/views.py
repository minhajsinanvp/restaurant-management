from __future__ import annotations

from django.db import transaction
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.exceptions import envelope, error_envelope
from apps.core.models import User
from apps.core.permissions import HasPlanFeature, IsTenantMember, tenant_permission
from apps.core.selectors import list_enabled_features
from apps.core.serializers import TenantSerializer
from apps.core.roles import Cap


@api_view(["GET", "HEAD"])  # HEAD: `curl -I` smoke checks and uptime monitors
@permission_classes([AllowAny])
def health(request):
    return Response(
        envelope(
            data={"service": "meelmate-api", "product": "MeelMate"},
            request_id=getattr(request, "request_id", None),
        )
    )


@api_view(["GET"])
@permission_classes([IsTenantMember])
def me_tenant(request):
    tenant = getattr(request, "tenant", None)
    if tenant is None:
        return Response(
            envelope(data=None, request_id=getattr(request, "request_id", None)),
            status=404,
        )
    data = TenantSerializer(tenant).data
    data["features"] = list_enabled_features(tenant)
    from apps.core.branch_serializers import BranchSerializer
    from apps.core.branch_services import list_branches

    data["branches"] = BranchSerializer(
        list_branches(tenant, active_only=True), many=True
    ).data
    branch = getattr(request, "branch", None)
    data["current_branch"] = BranchSerializer(branch).data if branch else None
    return Response(envelope(data=data, request_id=getattr(request, "request_id", None)))


@api_view(["GET", "PATCH"])
@permission_classes([tenant_permission(write=Cap.SHOP_SETTINGS_WRITE)])
def tenant_settings(request):
    """Shop prefs readable by any authed staff; writable by owner/manager."""
    tenant = getattr(request, "tenant", None)
    rid = getattr(request, "request_id", None)
    if tenant is None:
        return Response(
            error_envelope(
                code="tenant_required",
                message="X-Tenant-Slug header required",
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    if not request.user or not request.user.is_authenticated:
        return Response(
            error_envelope(
                code="auth_required",
                message="Authentication required",
                request_id=rid,
            ),
            status=status.HTTP_401_UNAUTHORIZED,
        )

    if request.method == "GET":
        return Response(envelope(data=_settings_payload(tenant), request_id=rid))

    if request.user.role not in (User.Role.OWNER, User.Role.MANAGER):
        return Response(
            error_envelope(
                code="forbidden",
                message="Only owner or manager can change shop settings",
                request_id=rid,
            ),
            status=status.HTTP_403_FORBIDDEN,
        )

    from apps.core.shop_profile import (
        TENANT_PROFILE_FIELDS,
        ProfileValidationError,
        update_shop_profile,
    )

    body = request.data or {}
    profile_data = {k: body[k] for k in TENANT_PROFILE_FIELDS if k in body}
    if "waiters_can_bill" not in body and not profile_data:
        return Response(
            error_envelope(
                code="validation_error",
                message="Send waiters_can_bill and/or shop profile fields",
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )

    if "waiters_can_bill" in body and not isinstance(body.get("waiters_can_bill"), bool):
        return Response(
            error_envelope(
                code="validation_error",
                message="waiters_can_bill must be a boolean",
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )

    with transaction.atomic():
        if profile_data:
            try:
                before = {k: getattr(tenant, k) for k in profile_data}
                update_shop_profile(tenant=tenant, data=profile_data)
                changed = {
                    k: {"from": before[k], "to": getattr(tenant, k)}
                    for k in profile_data
                    if before[k] != getattr(tenant, k)
                }
                if changed:
                    from apps.audit.services import record_audit

                    record_audit(
                        action="tenant.legal_profile.update",
                        tenant=tenant,
                        actor=request.user,
                        object_type="tenant",
                        object_id=str(tenant.id),
                        request_id=rid or "",
                        payload={"changed": changed},
                    )
            except ProfileValidationError as exc:
                return Response(
                    error_envelope(
                        code="validation_error",
                        message=str(exc),
                        details=exc.errors,
                        request_id=rid,
                    ),
                    status=status.HTTP_400_BAD_REQUEST,
                )
        if "waiters_can_bill" in body:
            was = bool(tenant.waiters_can_bill)
            tenant.waiters_can_bill = body["waiters_can_bill"]
            tenant.save(update_fields=["waiters_can_bill"])
            from apps.audit.services import audit_request

            audit_request(
                request, action="tenant.settings.update", object_type="tenant",
                object_id=tenant.id, before={"waiters_can_bill": str(was)},
                after={"waiters_can_bill": str(tenant.waiters_can_bill)}, only_if_changed=True,
            )
    return Response(envelope(data=_settings_payload(tenant), request_id=rid))


def _settings_payload(tenant) -> dict:
    """waiters_can_bill + shop legal profile (shop-profile.md) + form options."""
    from apps.core.gst import GST_STATES
    from apps.core.models import Tenant
    from apps.core.shop_profile import REGIME_HELP, tenant_profile_dict

    return {
        "waiters_can_bill": bool(tenant.waiters_can_bill),
        **tenant_profile_dict(tenant),
        "options": {
            "tax_regimes": [
                {"value": value, "label": label, "help": REGIME_HELP.get(value, "")}
                for value, label in Tenant.TaxRegime.choices
            ],
            "states": [{"code": c, "name": n} for c, n in GST_STATES.items()],
        },
    }


class FeatureProbeView(APIView):
    """Example gated endpoint — requires plan feature billing.pos."""

    permission_classes = [IsTenantMember, HasPlanFeature]
    required_feature = "billing.pos"

    def get(self, request):
        return Response(
            envelope(
                data={"feature": self.required_feature},
                request_id=getattr(request, "request_id", None),
            )
        )
