from __future__ import annotations

from rest_framework import status
from rest_framework.authentication import SessionAuthentication, TokenAuthentication
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from apps.core.exceptions import envelope, error_envelope
from apps.printjobs.authentication import PrintAgentTokenAuthentication
from apps.printjobs.models import PrintJob
from apps.printjobs.serializers import (
    PrintAgentHeartbeatSerializer,
    PrintAgentSerializer,
    PrintJobAckSerializer,
    PrintJobSerializer,
)
from apps.printjobs.services import ack_print_job, upsert_agent_heartbeat
from apps.printjobs.tokens import ensure_print_agent_token, rotate_print_agent_token

_AGENT_OR_STAFF = [
    PrintAgentTokenAuthentication,
    TokenAuthentication,
    SessionAuthentication,
]
_STAFF_ONLY = [TokenAuthentication, SessionAuthentication]


def _require_tenant(request):
    tenant = getattr(request, "tenant", None)
    if tenant is None:
        return None, Response(
            error_envelope(
                code="tenant_required",
                message="X-Tenant-Slug header required",
                request_id=getattr(request, "request_id", None),
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return tenant, None


def _require_auth(request, rid):
    if not request.user or not request.user.is_authenticated:
        return Response(
            error_envelope(
                code="auth_required",
                message="Authentication required",
                request_id=rid,
            ),
            status=status.HTTP_401_UNAUTHORIZED,
        )
    return None


def _require_staff_user(request, rid):
    """Reject PrintAgent principal — Admin UI / rotate only."""
    err = _require_auth(request, rid)
    if err:
        return err
    if getattr(request.user, "is_print_agent", False):
        return Response(
            error_envelope(
                code="staff_required",
                message="Staff login required",
                request_id=rid,
            ),
            status=status.HTTP_403_FORBIDDEN,
        )
    return None


@api_view(["GET"])
@authentication_classes(_AGENT_OR_STAFF)
@permission_classes([AllowAny])
def print_job_list(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    qs = PrintJob.objects.for_tenant(tenant).order_by("created_at")
    st = request.query_params.get("status")
    if st:
        qs = qs.filter(status=st)
    kind = request.query_params.get("kind")
    if kind:
        qs = qs.filter(kind=kind)
    limit = min(int(request.query_params.get("limit") or 50), 200)
    qs = qs[:limit]
    return Response(
        envelope(data=PrintJobSerializer(qs, many=True).data, request_id=rid)
    )


@api_view(["POST"])
@authentication_classes(_AGENT_OR_STAFF)
@permission_classes([AllowAny])
def print_job_ack(request, job_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    try:
        job = PrintJob.objects.for_tenant(tenant).get(pk=job_id)
    except PrintJob.DoesNotExist:
        return Response(
            error_envelope(code="not_found", message="Print job not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )

    ser = PrintJobAckSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        job = ack_print_job(
            tenant=tenant,
            job=job,
            status=ser.validated_data["status"],
            error_message=ser.validated_data.get("error_message") or "",
            device_label=ser.validated_data.get("device_label") or "",
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="print_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(envelope(data=PrintJobSerializer(job).data, request_id=rid))


@api_view(["POST"])
@authentication_classes(_AGENT_OR_STAFF)
@permission_classes([AllowAny])
def print_agent_heartbeat(request):
    """Cafe agent pings so Admin can see online/offline."""
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    ser = PrintAgentHeartbeatSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    data = ser.validated_data
    try:
        agent = upsert_agent_heartbeat(
            tenant=tenant,
            agent_id=data["agent_id"],
            device_label=data.get("device_label") or "",
            transport=data.get("transport") or "",
            os_name=data.get("os_name") or "",
            agent_version=data.get("agent_version") or "",
            printer_status=data.get("printer_status") or "online",
            meta=data.get("meta") or {},
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="agent_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(envelope(data=PrintAgentSerializer(agent).data, request_id=rid))


@api_view(["GET"])
@authentication_classes(_STAFF_ONLY)
@permission_classes([AllowAny])
def print_agent_list(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_staff_user(request, rid)
    if auth_err:
        return auth_err

    from apps.printjobs.models import PrintAgent

    qs = PrintAgent.objects.for_tenant(tenant).order_by("-last_seen", "agent_id")
    return Response(
        envelope(data=PrintAgentSerializer(qs, many=True).data, request_id=rid)
    )


@api_view(["GET", "POST"])
@authentication_classes(_STAFF_ONLY)
@permission_classes([AllowAny])
def print_agent_token(request):
    """Staff: view or rotate the shop print-agent developer token."""
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_staff_user(request, rid)
    if auth_err:
        return auth_err

    if request.method == "POST":
        token = rotate_print_agent_token(tenant)
    else:
        token = ensure_print_agent_token(tenant)
    return Response(envelope(data={"token": token}, request_id=rid))
