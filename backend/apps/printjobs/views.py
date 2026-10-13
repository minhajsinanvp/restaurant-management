from __future__ import annotations

from rest_framework import status
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.response import Response

from apps.core.authentication import ExpiringTokenAuthentication
from apps.core.exceptions import envelope, error_envelope
from apps.core.permissions import IsTenantMemberOrPrintAgent, tenant_permission
from apps.core.roles import Cap
from apps.printjobs.authentication import PrintAgentTokenAuthentication
from apps.printjobs.models import PrintJob
from apps.printjobs.serializers import (
    PrintAgentHeartbeatSerializer,
    PrintAgentSerializer,
    PrintJobAckSerializer,
    PrintJobSerializer,
)
from apps.printjobs.services import (
    ack_print_job,
    expire_stale_print_jobs,
    list_agent_pending_jobs,
    print_job_timeout_seconds,
    retry_print_jobs,
    upsert_agent_heartbeat,
)

# Only these three endpoints (poll / ack / heartbeat) accept the PrintAgent token;
# it is NOT in REST_FRAMEWORK's default authenticators, so it is ignored elsewhere.
_AGENT_OR_STAFF = [
    PrintAgentTokenAuthentication,
    ExpiringTokenAuthentication,
    SessionAuthentication,
]
_STAFF_ONLY = [ExpiringTokenAuthentication, SessionAuthentication]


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
@permission_classes([IsTenantMemberOrPrintAgent])
def print_job_list(request):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err

    st = request.query_params.get("status")
    kind = request.query_params.get("kind")
    limit = min(int(request.query_params.get("limit") or 50), 200)
    is_agent = getattr(request.user, "is_print_agent", False)

    # Agent pending poll: expire stale first; only return still-eligible jobs.
    if is_agent and (not st or st == PrintJob.Status.PENDING):
        jobs = list_agent_pending_jobs(tenant=tenant, limit=limit)
        if kind:
            jobs = [j for j in jobs if j.kind == kind]
        return Response(
            envelope(data=PrintJobSerializer(jobs, many=True).data, request_id=rid)
        )

    # Staff / other filters — still expire so UI stays accurate.
    expire_stale_print_jobs(tenant=tenant)
    qs = PrintJob.objects.for_tenant(tenant).order_by("-queued_at", "-created_at")
    if st:
        qs = qs.filter(status=st)
    if kind:
        qs = qs.filter(kind=kind)
    qs = qs[:limit]
    return Response(
        envelope(data=PrintJobSerializer(qs, many=True).data, request_id=rid)
    )


@api_view(["POST"])
@authentication_classes(_AGENT_OR_STAFF)
@permission_classes([IsTenantMemberOrPrintAgent])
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
@permission_classes([IsTenantMemberOrPrintAgent])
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
@permission_classes([tenant_permission(read=Cap.PRINT_JOBS, write=Cap.PRINT_JOBS)])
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


@api_view(["POST"])
@authentication_classes(_STAFF_ONLY)
@permission_classes([tenant_permission(read=Cap.PRINT_JOBS, write=Cap.PRINT_JOBS)])
def print_job_retry(request, job_id):
    """Shop staff: re-queue one failed job for the agent."""
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_staff_user(request, rid)
    if auth_err:
        return auth_err

    try:
        job = PrintJob.objects.for_tenant(tenant).get(pk=job_id)
    except PrintJob.DoesNotExist:
        return Response(
            error_envelope(code="not_found", message="Print job not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    if job.status != PrintJob.Status.FAILED:
        return Response(
            error_envelope(
                code="print_error",
                message="Only failed jobs can be retried",
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    updated = retry_print_jobs(tenant=tenant, job_ids=[job.id])
    return Response(
        envelope(data=PrintJobSerializer(updated[0]).data, request_id=rid)
    )


@api_view(["POST"])
@authentication_classes(_STAFF_ONLY)
@permission_classes([tenant_permission(read=Cap.PRINT_JOBS, write=Cap.PRINT_JOBS)])
def print_job_retry_bulk(request):
    """Shop staff: retry selected failed jobs, or all failed if ids omitted."""
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_staff_user(request, rid)
    if auth_err:
        return auth_err

    raw_ids = request.data.get("ids") if request.data is not None else None
    job_ids = None
    if raw_ids is not None:
        if not isinstance(raw_ids, list) or not raw_ids:
            return Response(
                error_envelope(
                    code="validation_error",
                    message="ids must be a non-empty list of job UUIDs",
                    request_id=rid,
                ),
                status=status.HTTP_400_BAD_REQUEST,
            )
        job_ids = raw_ids
    updated = retry_print_jobs(tenant=tenant, job_ids=job_ids)
    return Response(
        envelope(
            data=PrintJobSerializer(updated, many=True).data,
            request_id=rid,
            meta={"retried": len(updated)},
        )
    )


@api_view(["GET", "PATCH"])
@authentication_classes(_STAFF_ONLY)
@permission_classes([tenant_permission(write=Cap.PRINT_SETTINGS_WRITE)])
def print_settings(request):
    """Shop staff: print timeout (seconds before auto-fail)."""
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_staff_user(request, rid)
    if auth_err:
        return auth_err

    if request.method == "PATCH":
        raw = request.data.get("print_job_timeout_seconds")
        if raw is None:
            return Response(
                error_envelope(
                    code="validation_error",
                    message="print_job_timeout_seconds required",
                    request_id=rid,
                ),
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            seconds = int(raw)
        except (TypeError, ValueError):
            return Response(
                error_envelope(
                    code="validation_error",
                    message="print_job_timeout_seconds must be an integer",
                    request_id=rid,
                ),
                status=status.HTTP_400_BAD_REQUEST,
            )
        seconds = max(5, min(seconds, 600))
        tenant.print_job_timeout_seconds = seconds
        tenant.save(update_fields=["print_job_timeout_seconds"])

    return Response(
        envelope(
            data={
                "print_job_timeout_seconds": print_job_timeout_seconds(tenant),
                "print_bill_on_close": tenant.print_bill_on_close,
                "print_kot_on_send": tenant.print_kot_on_send,
            },
            request_id=rid,
        )
    )
