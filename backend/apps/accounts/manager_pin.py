"""Manager PIN verification for voids and high discounts."""

from django.contrib.auth.hashers import check_password, make_password
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsTenantStaff
from apps.billing.models import RestaurantSettings
from apps.tenants.logging import log_action
from apps.tenants.viewsets import get_request_tenant


def verify_manager_pin(tenant, pin: str) -> bool:
    pin = (pin or "").strip()
    if len(pin) != 4 or not pin.isdigit():
        return False
    settings, _ = RestaurantSettings.objects.get_or_create(
        tenant=tenant,
        defaults={"restaurant_name": tenant.name},
    )
    if not settings.manager_pin_hash:
        return False
    return check_password(pin, settings.manager_pin_hash)


def set_manager_pin(settings: RestaurantSettings, pin: str) -> None:
    pin = (pin or "").strip()
    if len(pin) != 4 or not pin.isdigit():
        raise ValueError("Manager PIN must be exactly 4 digits.")
    settings.manager_pin_hash = make_password(pin)
    settings.save(update_fields=["manager_pin_hash"])


def require_manager_pin_or_403(tenant, pin: str):
    if verify_manager_pin(tenant, pin):
        return None
    pin = (pin or "").strip()
    if not pin:
        return Response(
            {"detail": "Manager PIN required.", "code": "manager_pin_required"},
            status=status.HTTP_403_FORBIDDEN,
        )
    return Response(
        {"detail": "Wrong manager PIN.", "code": "manager_pin_invalid"},
        status=status.HTTP_403_FORBIDDEN,
    )


class VerifyManagerPinView(APIView):
    permission_classes = [IsTenantStaff]

    def post(self, request):
        tenant = get_request_tenant(request)
        pin = request.data.get("pin", "")
        ok = verify_manager_pin(tenant, pin)
        if not ok:
            log_action(
                tenant=tenant,
                user=request.user,
                action="auth.manager_pin_failed",
                message="Failed manager PIN check",
                request=request,
            )
            return Response({"ok": False, "detail": "Invalid manager PIN"}, status=status.HTTP_403_FORBIDDEN)
        return Response({"ok": True})
