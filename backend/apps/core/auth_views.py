"""Staff auth for POS / mobile — TokenAuthentication."""
from __future__ import annotations

from django.contrib.auth import authenticate
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from apps.core.authentication import (
    device_label_from_request,
    issue_token,
    revoke_all_tokens,
    revoke_token,
)
from apps.core.exceptions import envelope, error_envelope
from apps.core.lifecycle import MODE_SUSPENDED, TenantSuspended, tenant_access, tenant_access_payload
from apps.core.models import AuthToken, User
from apps.core.roles import Cap
from apps.core.selectors import list_enabled_features
from apps.core.serializers import TenantSerializer, UserSerializer
from apps.core.permissions import IsAuthenticatedUser, tenant_permission
from apps.core.tenant_host import TENANT_REQUIRED_MESSAGE
from apps.core.throttling import (
    HandoffRedeemRateThrottle,
    LoginRateThrottle,
    ManagerPinRateThrottle,
)
from apps.core.approvals import (
    APPROVAL_TTL_SECONDS,
    Approval,
    find_approver,
    issue_approval,
    parse_approval_amount,
    set_manager_pin,
)
from apps.core.handoff import (
    HANDOFF_TTL_SECONDS,
    SURFACES,
    issue_handoff_code,
    redeem_handoff_code,
)
from apps.audit.services import audit_login, record_audit


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([LoginRateThrottle])
def login(request):
    rid = getattr(request, "request_id", None)
    tenant = getattr(request, "tenant", None)
    if tenant is None:
        return Response(
            error_envelope(
                code="tenant_required",
                message=TENANT_REQUIRED_MESSAGE,
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )

    ident = (
        (request.data.get("username") or request.data.get("email") or "").strip().lower()
    )
    password = (request.data.get("password") or "").strip()
    if not ident or not password:
        return Response(
            error_envelope(
                code="validation_error",
                message="username and password required",
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )

    qs = User.objects.filter(tenant=tenant, is_active=True)
    user = (
        qs.filter(login_name__iexact=ident).first()
        or qs.filter(email__iexact=ident).first()
        or qs.filter(username__iexact=ident).first()
        or qs.filter(username__iexact=f"{tenant.slug}__{ident}").first()
    )
    if user is None or not user.check_password(password):
        user = authenticate(
            request, username=f"{tenant.slug}__{ident}", password=password
        )
    # staff.md § Staff with no login: refused like a wrong password.
    if user is None or not user.is_active or user.tenant_id != tenant.id or not user.can_sign_in:
        return Response(
            error_envelope(
                code="auth_failed",
                message="Invalid credentials",
                request_id=rid,
            ),
            status=status.HTTP_401_UNAUTHORIZED,
        )

    if tenant_access(tenant)[0] == MODE_SUSPENDED:
        # Only callers with valid credentials learn the shop is suspended (tenant-lifecycle.md).
        return _suspended_response(rid)

    label, user_agent = device_label_from_request(request)
    token = issue_token(user, device_label=label, user_agent=user_agent)
    # audit.md § New actions: one row per password sign-in, ``new_device`` flags a device
    # this person never signed in on before.
    audit_login(user=user, device=token.device_label, request_id=rid or "")
    return Response(
        envelope(
            data={
                "token": token.key,
                "user": UserSerializer(user).data,
            },
            request_id=rid,
        )
    )


def _suspended_response(rid):
    return Response(
        error_envelope(
            code=TenantSuspended.default_code,
            message=str(TenantSuspended.default_detail),
            request_id=rid,
        ),
        status=status.HTTP_403_FORBIDDEN,
    )


def _current_token(request) -> AuthToken | None:
    auth = getattr(request, "auth", None)
    return auth if isinstance(auth, AuthToken) else None


@api_view(["POST"])
@permission_classes([IsAuthenticatedUser])
def logout(request):
    """Revoke only the calling device's token (auth.md)."""
    rid = getattr(request, "request_id", None)
    token = _current_token(request)
    if token is not None:
        revoke_token(token)
    record_audit(
        action="auth.logout",
        tenant=request.user.tenant,
        actor=request.user,
        object_type="User",
        object_id=str(request.user.id),
        request_id=rid or "",
        payload={"device": token.device_label if token is not None else ""},
    )
    return Response(envelope(data={"logged_out": True}, request_id=rid))


@api_view(["POST"])
@permission_classes([IsAuthenticatedUser])
def logout_all(request):
    """Revoke every token of the caller — all devices (auth.md)."""
    rid = getattr(request, "request_id", None)
    revoked = revoke_all_tokens(request.user)
    record_audit(
        action="auth.logout_all",
        tenant=request.user.tenant,
        actor=request.user,
        object_type="user",
        object_id=str(request.user.id),
        request_id=rid or "",
        payload={"revoked": revoked},
    )
    return Response(envelope(data={"logged_out": True, "revoked": revoked}, request_id=rid))


@api_view(["GET"])
@permission_classes([IsAuthenticatedUser])
def me(request):
    rid = getattr(request, "request_id", None)
    tenant = getattr(request, "tenant", None) or request.user.tenant
    data = {
        "user": UserSerializer(request.user).data,
        "tenant": TenantSerializer(tenant).data,
        "features": list_enabled_features(tenant),
        "access": tenant_access_payload(tenant),
    }
    return Response(envelope(data=data, request_id=rid))


# ---------------------------------------------------------------------------
# Signed-in devices (auth.md "Per-device tokens")
# ---------------------------------------------------------------------------
def _live_tokens(user):
    from django.db.models import Q
    from django.utils import timezone

    from apps.core.authentication import token_ttl

    now = timezone.now()
    qs = AuthToken.objects.filter(user=user).filter(
        Q(expires_at__isnull=True) | Q(expires_at__gt=now)
    )
    ttl = token_ttl()
    if ttl:
        qs = qs.filter(created_at__gte=now - ttl)
    return qs.order_by("-created_at")


def _device_row(token: AuthToken, current: AuthToken | None) -> dict:
    return {
        "id": str(token.id),
        "device_label": token.device_label,
        "created_at": token.created_at.isoformat(),
        "last_used_at": token.last_used_at.isoformat() if token.last_used_at else None,
        "expires_at": token.expires_at.isoformat() if token.expires_at else None,
        "current": current is not None and token.pk == current.pk,
    }


def _not_found(rid, message="Device not found"):
    return Response(
        error_envelope(code="not_found", message=message, request_id=rid),
        status=status.HTTP_404_NOT_FOUND,
    )


@api_view(["GET"])
@permission_classes([IsAuthenticatedUser])
def my_devices(request):
    rid = getattr(request, "request_id", None)
    current = _current_token(request)
    rows = [_device_row(t, current) for t in _live_tokens(request.user)]
    return Response(envelope(data=rows, request_id=rid))


@api_view(["DELETE"])
@permission_classes([IsAuthenticatedUser])
def my_device_detail(request, device_id):
    rid = getattr(request, "request_id", None)
    token = AuthToken.objects.filter(user=request.user, pk=device_id).first()
    if token is None:
        return _not_found(rid)
    current = _current_token(request)
    is_current = current is not None and current.pk == token.pk
    revoke_token(token)
    record_audit(
        action="auth.device.revoked",
        tenant=request.user.tenant,
        actor=request.user,
        object_type="auth_token",
        object_id=str(device_id),
        request_id=rid or "",
        payload={"user_id": str(request.user.id), "device_label": token.device_label},
    )
    return Response(envelope(data={"revoked": True, "current": is_current}, request_id=rid))


def _can_manage_devices_of(actor: User, target: User) -> bool:
    """Owner → anyone in the shop; manager → staff below manager (staff password rules)."""
    if actor.pk == target.pk or actor.role == User.Role.OWNER:
        return True
    if actor.role == User.Role.MANAGER:
        return target.role not in (User.Role.OWNER, User.Role.MANAGER)
    return False


def _staff_target(request, user_id):
    """(target, error_response) — tenant-scoped lookup + hierarchy check."""
    from apps.core.api_errors import RoleForbidden

    rid = getattr(request, "request_id", None)
    target = User.objects.filter(tenant=request.tenant, pk=user_id).first()
    if target is None:
        return None, _not_found(rid, "Staff member not found")
    if not _can_manage_devices_of(request.user, target):
        raise RoleForbidden()
    return target, None


_STAFF_DEVICES = tenant_permission(read=Cap.STAFF_MANAGE, write=Cap.STAFF_MANAGE)


@api_view(["GET", "DELETE"])
@permission_classes([_STAFF_DEVICES])
def staff_devices(request, user_id):
    """Owner/manager: list a staff member's devices, or revoke all of them."""
    rid = getattr(request, "request_id", None)
    target, err = _staff_target(request, user_id)
    if err:
        return err
    if request.method == "GET":
        current = _current_token(request)
        rows = [_device_row(t, current) for t in _live_tokens(target)]
        return Response(envelope(data=rows, request_id=rid))
    revoked = revoke_all_tokens(target)
    record_audit(
        action="staff.devices.revoked",
        tenant=request.tenant,
        actor=request.user,
        object_type="user",
        object_id=str(target.id),
        request_id=rid or "",
        payload={"revoked": revoked, "scope": "all"},
    )
    return Response(envelope(data={"revoked": revoked}, request_id=rid))


@api_view(["DELETE"])
@permission_classes([_STAFF_DEVICES])
def staff_device_detail(request, user_id, device_id):
    rid = getattr(request, "request_id", None)
    target, err = _staff_target(request, user_id)
    if err:
        return err
    token = AuthToken.objects.filter(user=target, pk=device_id).first()
    if token is None:
        return _not_found(rid)
    revoke_token(token)
    record_audit(
        action="auth.device.revoked",
        tenant=request.tenant,
        actor=request.user,
        object_type="auth_token",
        object_id=str(device_id),
        request_id=rid or "",
        payload={"user_id": str(target.id), "device_label": token.device_label},
    )
    return Response(envelope(data={"revoked": True}, request_id=rid))


@api_view(["POST"])
@permission_classes([IsAuthenticatedUser])
def change_password(request):
    rid = getattr(request, "request_id", None)
    current_password = request.data.get("current_password") or ""
    new_password = request.data.get("new_password") or ""
    try:
        from apps.core.staff_services import change_own_password

        label, user_agent = device_label_from_request(request)
        user, token_key = change_own_password(
            user=request.user,
            current_password=current_password,
            new_password=new_password,
            device_label=label,
            user_agent=user_agent,
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="auth_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(
        envelope(
            data={
                "token": token_key,
                "user": UserSerializer(user).data,
            },
            request_id=rid,
        )
    )


@api_view(["POST"])
@throttle_classes([ManagerPinRateThrottle])
def manager_approval(request):
    """Manager types PIN on a staff device → single-use approval token (manager-approval.md)."""
    rid = getattr(request, "request_id", None)
    action = (request.data.get("action") or "").strip()
    if action not in Approval.ALL:
        return Response(
            error_envelope(code="validation_error", message="Unknown action", request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    approver = find_approver(tenant=request.tenant, pin=request.data.get("pin") or "")
    if approver is None:
        return Response(
            error_envelope(code="invalid_pin", message="Incorrect manager PIN", request_id=rid),
            status=status.HTTP_403_FORBIDDEN,
        )
    # Optional binding (manager-approval.md): target object + approved ceiling.
    object_type = str(request.data.get("object_type") or "").strip()[:64]
    object_id = str(request.data.get("object_id") or "").strip()[:64]
    amount_unit = str(request.data.get("amount_unit") or "money").strip()
    try:
        amount = parse_approval_amount(request.data.get("amount"))
        token = issue_approval(
            tenant=request.tenant,
            approver=approver,
            action=action,
            requested_by=request.user,
            object_type=object_type,
            object_id=object_id,
            amount=amount,
            amount_unit=amount_unit,
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="validation_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    record_audit(
        action="manager_approval.issued",
        tenant=request.tenant,
        actor=approver,
        object_type="user",
        object_id=str(request.user.id),
        request_id=rid or "",
        payload={
            "approved_action": action,
            "requested_by": str(request.user.id),
            "object_type": object_type,
            "object_id": object_id,
            "amount": str(amount) if amount is not None else "",
            "amount_unit": amount_unit if amount is not None else "",
        },
    )
    return Response(
        envelope(
            data={
                "approval_token": token,
                "action": action,
                "object_type": object_type,
                "object_id": object_id,
                "amount": str(amount) if amount is not None else None,
                "amount_unit": amount_unit if amount is not None else None,
                "approver": {"id": str(approver.id), "name": approver.login_name},
                "expires_in": APPROVAL_TTL_SECONDS,
            },
            request_id=rid,
        )
    )


@api_view(["POST"])
@throttle_classes([ManagerPinRateThrottle])
def manager_pin(request):
    """Owner/manager sets their own approval PIN (requires current password)."""
    rid = getattr(request, "request_id", None)
    if not request.user.check_password(request.data.get("current_password") or ""):
        return Response(
            error_envelope(code="auth_error", message="Current password is incorrect", request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    try:
        set_manager_pin(user=request.user, pin=request.data.get("pin") or "")
    except ValueError as exc:
        return Response(
            error_envelope(code="validation_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    record_audit(
        action="manager_pin.set",
        tenant=request.tenant,
        actor=request.user,
        object_type="user",
        object_id=str(request.user.id),
        request_id=rid or "",
    )
    return Response(envelope(data={"pin_set": True}, request_id=rid))


HANDOFF_INVALID_MESSAGE = "This sign-in link has expired. Please sign in."


@api_view(["POST"])
def handoff_create(request):
    """Signed-in staff → one-time code to open another surface / the cafe subdomain (auth.md)."""
    rid = getattr(request, "request_id", None)
    surface = (request.data.get("surface") or "").strip().lower()
    if surface not in SURFACES:
        return Response(
            error_envelope(
                code="validation_error", message="surface must be pos, admin or kds", request_id=rid
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    try:
        code = issue_handoff_code(
            user=request.user,
            surface=surface,
            binding=request.data.get("binding"),
            branch_id=request.data.get("branch_id"),
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="validation_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    except PermissionError as exc:
        return Response(
            error_envelope(code="role_forbidden", message=str(exc), request_id=rid),
            status=status.HTTP_403_FORBIDDEN,
        )
    return Response(
        envelope(data={"code": code, "expires_in": HANDOFF_TTL_SECONDS}, request_id=rid)
    )


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([HandoffRedeemRateThrottle])
def handoff_redeem(request):
    """Anonymous: exchange a one-time handoff code for a session (same payload as login)."""
    rid = getattr(request, "request_id", None)
    tenant = getattr(request, "tenant", None)
    if tenant is None:
        return Response(
            error_envelope(code="tenant_required", message=TENANT_REQUIRED_MESSAGE, request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    surface = (request.data.get("surface") or "").strip().lower()
    result = redeem_handoff_code(
        code=request.data.get("code") or "",
        tenant=tenant,
        surface=surface,
        binding=request.data.get("binding"),
    )
    if result is None:
        return Response(
            error_envelope(code="handoff_invalid", message=HANDOFF_INVALID_MESSAGE, request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    user, branch_id = result
    if tenant_access(tenant)[0] == MODE_SUSPENDED:
        return _suspended_response(rid)
    label, user_agent = device_label_from_request(request)
    token = issue_token(user, device_label=label, user_agent=user_agent)
    record_audit(
        action="auth.handoff.redeemed",
        tenant=tenant,
        actor=user,
        object_type="user",
        object_id=str(user.id),
        request_id=rid or "",
        payload={"surface": surface},
    )
    return Response(
        envelope(
            data={
                "token": token.key,
                "user": UserSerializer(user).data,
                "surface": surface,
                "branch_id": branch_id,
            },
            request_id=rid,
        )
    )
