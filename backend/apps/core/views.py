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

    from apps.core.module_gates import require_settings_fields
    from apps.core.shop_profile import (
        TENANT_PROFILE_FIELDS,
        ProfileValidationError,
        update_shop_profile,
    )

    body = request.data or {}
    # quick-bill.md § Printing when a bill is paid: superadmin only since 2026-10-29
    # (``ops/tenants/<id>/bill-printing/``), so the whole PATCH is refused, nothing saved.
    if hasattr(body, "keys") and "paid_bill_print" in body:
        return Response(
            error_envelope(
                code="managed_by_support",
                message="Bill printing is set by MeelMate support.",
                request_id=rid,
            ),
            status=status.HTTP_403_FORBIDDEN,
        )
    # manager-approval.md § Shop setting: one switch, superadmin only since 2026-10-30
    # (``ops/tenants/<id>/manager-pin/``); the old skip list too. Whole PATCH refused.
    if hasattr(body, "keys") and ("manager_pin_required" in body or "manager_pin_skip" in body):
        return Response(
            error_envelope(
                code="managed_by_support",
                message="Manager PIN is set by MeelMate support.",
                request_id=rid,
            ),
            status=status.HTTP_403_FORBIDDEN,
        )
    # Each field belongs to one screen's switch (plan-modules.md § Server gating map):
    # shop profile / Staff (waiters_can_bill) → 403 when off.
    require_settings_fields(tenant, body.keys() if hasattr(body, "keys") else ())
    profile_data = {k: body[k] for k in TENANT_PROFILE_FIELDS if k in body}
    # Plain boolean shop switches (shop-profile.md; packing-charge.md; takeaway-tokens.md).
    flags = {k: body[k] for k in _SETTINGS_FLAGS if k in body}
    numbers = {k: body[k] for k in _SETTINGS_VALUES if k in body}
    has_page = "public_page" in body
    if not flags and not numbers and not profile_data and not has_page:
        return Response(
            error_envelope(
                code="validation_error",
                message=(
                    "Send waiters_can_bill, packing_charge_enabled, prices_include_tax, "
                    "tokens_enabled, token_max, day_end_hour, public_page "
                    "and/or shop profile fields"
                ),
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )

    for key, value in flags.items():
        if not isinstance(value, bool):
            return Response(
                error_envelope(
                    code="validation_error",
                    message=f"{key} must be a boolean",
                    details={key: f"{key} must be a boolean"},
                    request_id=rid,
                ),
                status=status.HTTP_400_BAD_REQUEST,
            )
    for key, raw in list(numbers.items()):
        value, message = _SETTINGS_VALUES[key](raw)
        if message:
            return Response(
                error_envelope(
                    code="validation_error",
                    message=message,
                    details={key: message},
                    request_id=rid,
                ),
                status=status.HTTP_400_BAD_REQUEST,
            )
        numbers[key] = value
    page_data: dict = {}
    if has_page:
        from apps.core.shop_page import PageValidationError, clean_page_update

        try:
            page_data = clean_page_update(body["public_page"])
        except PageValidationError as exc:
            return Response(
                error_envelope(
                    code="validation_error",
                    message=str(exc),
                    details=exc.errors,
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
        changes = {**flags, **numbers}
        if changes:
            before = {k: _setting_str(getattr(tenant, k)) for k in changes}
            for key, value in changes.items():
                setattr(tenant, key, value)
            tenant.save(update_fields=list(changes))
            from apps.audit.services import audit_request

            audit_request(
                request, action="tenant.settings.update", object_type="tenant",
                object_id=tenant.id, before=before,
                after={k: _setting_str(getattr(tenant, k)) for k in changes},
                only_if_changed=True,
            )
        if page_data:
            from apps.core.shop_page import apply_page_update

            page_changed = apply_page_update(tenant, page_data)
            if page_changed:
                from apps.audit.services import record_audit

                record_audit(
                    action="tenant.public_page.update",
                    tenant=tenant,
                    actor=request.user,
                    object_type="tenant",
                    object_id=str(tenant.id),
                    request_id=rid or "",
                    payload={"changed": page_changed},
                )
    return Response(envelope(data=_settings_payload(tenant), request_id=rid))


# Boolean shop switches PATCHed on /tenant/settings/ (audited ``tenant.settings.update``).
# ``manager_pin_required`` is superadmin only since 2026-10-30 (refused above).
_SETTINGS_FLAGS = (
    "waiters_can_bill", "packing_charge_enabled", "prices_include_tax", "tokens_enabled",
)


def _clean_token_max(value) -> tuple[int | None, str]:
    """``token_max`` (takeaway-tokens.md): 0 = never restart, else 9..9999. Accepts a
    JSON integer or a string of digits; never a boolean."""
    from apps.core.models import Tenant

    message = (
        f"token_max must be 0 (never restart) or {Tenant.TOKEN_MAX_MIN} to "
        f"{Tenant.TOKEN_MAX_MAX}"
    )
    if isinstance(value, bool):
        return None, message
    if isinstance(value, str) and value.strip().isdecimal():
        value = int(value.strip())
    if not isinstance(value, int):
        return None, message
    if value != 0 and not Tenant.TOKEN_MAX_MIN <= value <= Tenant.TOKEN_MAX_MAX:
        return None, message
    return value, ""


def _clean_day_end_hour(value) -> tuple[int | None, str]:
    """``day_end_hour`` (business-day.md): the hour (0-8, shop time) the business day ends."""
    from apps.core.business_day import MAX_DAY_END_HOUR

    message = f"day_end_hour must be a whole hour from 0 (midnight) to {MAX_DAY_END_HOUR}"
    if isinstance(value, bool):
        return None, message
    if isinstance(value, str) and value.strip().isdecimal():
        value = int(value.strip())
    if not isinstance(value, int) or not 0 <= value <= MAX_DAY_END_HOUR:
        return None, message
    return value, ""


# Number / choice shop settings PATCHed on /tenant/settings/: key → cleaner returning
# ``(value, error message)``. Audited with the flags.
_SETTINGS_VALUES = {
    "token_max": _clean_token_max,
    "day_end_hour": _clean_day_end_hour,
}


def _setting_str(value) -> str:
    """Audit before/after value: "True"/"False" for switches, the number / choice otherwise."""
    return str(value)


def _settings_payload(tenant) -> dict:
    """waiters_can_bill, packing_charge_enabled, prices_include_tax, tokens_enabled / token_max
    + shop legal profile (shop-profile.md) + form options."""
    from apps.core.gst import GST_STATES
    from apps.core.models import Tenant
    from apps.core.shop_page import page_settings
    from apps.core.shop_profile import REGIME_HELP, tenant_profile_dict

    return {
        "waiters_can_bill": bool(tenant.waiters_can_bill),
        # packing-charge.md: per-item packing on parcel bills (new bills only).
        "packing_charge_enabled": bool(tenant.packing_charge_enabled),
        # tax-profile.md § Tax-inclusive prices: menu prices include GST (new bills only).
        "prices_include_tax": bool(tenant.prices_include_tax),
        # takeaway-tokens.md: daily token on takeaway orders; restart after token_max (0 = never).
        "tokens_enabled": bool(tenant.tokens_enabled),
        "token_max": int(tenant.token_max),
        # business-day.md: the business day ends at this hour (0-8, shop time; default 5).
        "day_end_hour": int(tenant.day_end_hour),
        # manager-approval.md § Shop setting: the POS reads it to show the PIN box (read-only
        # here; the superadmin sets it).
        "manager_pin_required": bool(tenant.manager_pin_required),
        **tenant_profile_dict(tenant),
        # shop-page.md: public landing page at {slug}.meelmate.in/ (defaults filled).
        "public_page": page_settings(tenant),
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
