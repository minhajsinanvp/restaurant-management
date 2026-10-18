from __future__ import annotations

import uuid

from rest_framework import status
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.response import Response

from apps.audit.services import audit_request
from apps.core.authentication import ExpiringTokenAuthentication
from apps.core.exceptions import envelope, error_envelope
from apps.core.permissions import IsTenantMemberOrPrintAgent, tenant_permission
from apps.core.roles import Cap
from apps.printjobs.authentication import PrintAgentTokenAuthentication
from apps.printjobs.models import PrintJob
from apps.printjobs.serializers import (
    DrawerOpenSerializer,
    PrintAgentHeartbeatSerializer,
    PrintAgentSerializer,
    PrintAgentUpdateSerializer,
    PrintJobAckSerializer,
    PrintJobSerializer,
    PrintSettingsUpdateSerializer,
    PrintStationCreateSerializer,
    PrintStationSerializer,
    PrintStationUpdateSerializer,
)
from apps.printjobs.services import (
    CashDrawerDisabled,
    PrintAgentOnline,
    PrintConfigError,
    ack_print_job,
    branch_settings_rows,
    claim_agent_jobs,
    create_station,
    delete_agent,
    delete_station,
    expire_stale_print_jobs,
    open_cash_drawer,
    print_copies,
    print_job_timeout_seconds,
    retry_print_jobs,
    set_agent_stations,
    touch_agent_poll,
    update_branch_print_settings,
    update_station,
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
# Tenant fields PATCH /print-jobs/settings/ may change (audited print.settings.update).
_TENANT_PRINT_KEYS = ("print_job_timeout_seconds", "print_bill_on_close", "print_kot_on_send")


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

    params = request.query_params
    st = params.get("status")
    kind = params.get("kind")
    try:
        limit = max(1, min(int(params.get("limit") or 50), 200))
    except (TypeError, ValueError):
        limit = 50
    is_agent = getattr(request.user, "is_print_agent", False)

    # Agent pending poll: expire stale, then CLAIM (pending → printing) the still-eligible
    # jobs routed to this agent (print-jobs.md § Routing (poll), § Claim on poll).
    if is_agent and (not st or st == PrintJob.Status.PENDING):
        agent = None
        if params.get("agent_id"):
            stations = params.get("stations")
            try:
                agent = touch_agent_poll(
                    tenant=tenant,
                    agent_id=params.get("agent_id"),
                    stations=_csv(stations) if stations is not None else None,
                    branch_code=params.get("branch"),
                )
            except ValueError as exc:
                return Response(
                    error_envelope(code="agent_error", message=str(exc), request_id=rid),
                    status=status.HTTP_400_BAD_REQUEST,
                )
        kinds = _csv(params.get("kinds")) if params.get("kinds") else None
        if kind:
            kinds = [k for k in (kinds or [kind]) if k == kind]
            if not kinds:
                return Response(envelope(data=[], request_id=rid))
        jobs = claim_agent_jobs(tenant=tenant, agent=agent, kinds=kinds, limit=limit)
        return Response(
            envelope(data=PrintJobSerializer(jobs, many=True).data, request_id=rid)
        )

    # Staff / other filters — still expire so UI stays accurate.
    order_id = None
    raw_order = (params.get("order") or "").strip()
    if raw_order:
        # POS ticket print status (print-jobs.md § POS print status) is staff data only.
        if is_agent:
            return Response(
                error_envelope(
                    code="staff_required", message="Staff login required", request_id=rid
                ),
                status=status.HTTP_403_FORBIDDEN,
            )
        try:
            order_id = uuid.UUID(raw_order)
        except ValueError:
            return Response(
                error_envelope(
                    code="validation_error",
                    message="order must be a valid UUID",
                    details={"order": ["Must be a valid UUID."]},
                    request_id=rid,
                ),
                status=status.HTTP_400_BAD_REQUEST,
            )
    expire_stale_print_jobs(tenant=tenant)
    qs = (
        PrintJob.objects.for_tenant(tenant)
        .select_related("station")
        .order_by("-queued_at", "-created_at")
    )
    if st:
        qs = qs.filter(status=st)
    if kind:
        qs = qs.filter(kind=kind)
    if order_id is not None:
        # Tenant-scoped above: another shop's order id simply matches nothing → [].
        qs = qs.filter(order_id=order_id)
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
            printer_status=data.get("printer_status"),  # normalised in the service
            meta=data.get("meta") or {},
            stations=data.get("stations"),
            branch_code=data.get("branch"),
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="agent_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    # 0.6.0 Mac app shows "Connected to <shop>" after setup (heartbeat only, not agents list).
    body = {
        **PrintAgentSerializer(agent).data,
        "shop": {"name": tenant.name, "slug": tenant.slug},
    }
    return Response(envelope(data=body, request_id=rid))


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

    qs = (
        PrintAgent.objects.for_tenant(tenant)
        .prefetch_related("stations")
        .order_by("-last_seen", "agent_id")
    )
    return Response(
        envelope(data=PrintAgentSerializer(qs, many=True).data, request_id=rid)
    )


@api_view(["PATCH", "DELETE"])
@authentication_classes(_STAFF_ONLY)
@permission_classes([tenant_permission(write=Cap.PRINT_SETTINGS_WRITE)])
def print_agent_detail(request, agent_pk):
    """Owner/manager: assign the stations an agent prints (``[]`` = catch-all), or remove an
    old (offline) agent."""
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_staff_user(request, rid)
    if auth_err:
        return auth_err
    from apps.printjobs.models import PrintAgent

    agent = PrintAgent.objects.for_tenant(tenant).filter(pk=agent_pk).first()
    if agent is None:
        return _not_found("Print agent not found", rid)
    if request.method == "DELETE":
        snapshot = {
            "agent_id": agent.agent_id,
            "device_label": agent.device_label,
            "agent_version": agent.agent_version,
            "last_seen": agent.last_seen.isoformat() if agent.last_seen else None,
        }
        try:
            delete_agent(tenant=tenant, agent=agent)
        except PrintAgentOnline:
            return Response(
                error_envelope(
                    code="agent_online",
                    message="This print app is running. Quit it on that computer first, then remove it.",
                    request_id=rid,
                ),
                status=status.HTTP_409_CONFLICT,
            )
        audit_request(
            request,
            action="print.agent.delete",
            object_type="PrintAgent",
            object_id=str(agent_pk),
            payload=snapshot,
        )
        return Response(envelope(data={"id": str(agent_pk), "deleted": True}, request_id=rid))
    ser = PrintAgentUpdateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    before = sorted(str(s.id) for s in agent.stations.all())
    try:
        set_agent_stations(tenant=tenant, agent=agent, station_ids=ser.validated_data["station_ids"])
    except PrintConfigError as exc:
        return _config_error(exc, rid)
    after = sorted(str(s.id) for s in agent.stations.all())
    audit_request(
        request,
        action="print.agent.stations",
        object_type="PrintAgent",
        object_id=str(agent.id),
        payload={"agent_id": agent.agent_id},
        before={"station_ids": ",".join(before)},
        after={"station_ids": ",".join(after)},
        only_if_changed=True,
    )
    agent = PrintAgent.objects.prefetch_related("stations").get(pk=agent.pk)
    return Response(envelope(data=PrintAgentSerializer(agent).data, request_id=rid))


def _not_found(message, rid):
    return Response(
        error_envelope(code="not_found", message=message, request_id=rid),
        status=status.HTTP_404_NOT_FOUND,
    )


def _config_error(exc, rid):
    return Response(
        error_envelope(code="validation_error", message=str(exc), request_id=rid),
        status=status.HTTP_400_BAD_REQUEST,
    )


def _csv(raw) -> list[str]:
    return [part.strip() for part in str(raw or "").split(",") if part.strip()]


def _stations_qs(tenant):
    from apps.printjobs.models import PrintStation

    return (
        PrintStation.objects.for_tenant(tenant)
        .select_related("branch")
        .prefetch_related("agents")
        .order_by("branch__code", "sort_order", "name")
    )


@api_view(["GET", "POST"])
@authentication_classes(_STAFF_ONLY)
@permission_classes([tenant_permission(read=Cap.PRINT_JOBS, write=Cap.PRINT_SETTINGS_WRITE)])
def print_station_list(request):
    """Stations (kitchen / bar / receipt) — list for floor roles, create for managers."""
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_staff_user(request, rid)
    if auth_err:
        return auth_err

    if request.method == "GET":
        return Response(
            envelope(
                data=PrintStationSerializer(_stations_qs(tenant), many=True).data,
                request_id=rid,
            )
        )

    ser = PrintStationCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        station = create_station(tenant=tenant, **ser.validated_data)
    except PrintConfigError as exc:
        return _config_error(exc, rid)
    audit_request(
        request,
        action="print.station.create",
        object_type="PrintStation",
        object_id=str(station.id),
        payload={"code": station.code, "name": station.name, "branch_id": str(station.branch_id)},
    )
    station = _stations_qs(tenant).get(pk=station.pk)
    return Response(
        envelope(data=PrintStationSerializer(station).data, request_id=rid),
        status=status.HTTP_201_CREATED,
    )


@api_view(["PATCH", "DELETE"])
@authentication_classes(_STAFF_ONLY)
@permission_classes([tenant_permission(write=Cap.PRINT_SETTINGS_WRITE)])
def print_station_detail(request, station_id):
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_staff_user(request, rid)
    if auth_err:
        return auth_err
    station = _stations_qs(tenant).filter(pk=station_id).first()
    if station is None:
        return _not_found("Station not found", rid)

    if request.method == "DELETE":
        info = {"code": station.code, "name": station.name, "branch_id": str(station.branch_id)}
        delete_station(tenant=tenant, station=station)
        audit_request(
            request,
            action="print.station.delete",
            object_type="PrintStation",
            object_id=str(station_id),
            payload=info,
        )
        return Response(envelope(data={"id": str(station_id), "deleted": True}, request_id=rid))

    ser = PrintStationUpdateSerializer(data=request.data, partial=True)
    ser.is_valid(raise_exception=True)
    if not ser.validated_data:
        return Response(
            error_envelope(code="validation_error", message="No fields to update", request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    try:
        update_station(tenant=tenant, station=station, **ser.validated_data)
    except PrintConfigError as exc:
        return _config_error(exc, rid)
    station = _stations_qs(tenant).get(pk=station.pk)
    return Response(envelope(data=PrintStationSerializer(station).data, request_id=rid))


@api_view(["POST"])
@authentication_classes(_STAFF_ONLY)
@permission_classes([tenant_permission(write=Cap.BILLING_WRITE)])
def cash_drawer_open(request):
    """Manual "no sale" drawer open: manager approval + reason + AuditLog ``cash_drawer.open``."""
    from django.db import transaction

    from apps.core.approvals import Approval, consume_manager_approval

    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_staff_user(request, rid)
    if auth_err:
        return auth_err
    ser = DrawerOpenSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    branch_id = ser.validated_data.get("branch_id")
    if branch_id is None:
        branch = getattr(request, "branch", None)
        branch_id = branch.id if branch is not None else None
    elif not tenant.branches.filter(pk=branch_id).exists():
        return _not_found("Branch not found", rid)
    reason = ser.validated_data["reason"]

    from apps.printjobs.services import branch_print_settings

    if not branch_print_settings(tenant, branch_id).cash_drawer_enabled:
        return Response(
            error_envelope(
                code="cash_drawer_disabled",
                message="The cash drawer is turned off for this branch (Admin → Printer).",
                request_id=rid,
            ),
            status=status.HTTP_409_CONFLICT,
        )
    with transaction.atomic():
        approver = consume_manager_approval(request, Approval.OPEN_DRAWER)
        try:
            job = open_cash_drawer(
                tenant=tenant, branch_id=branch_id, reason=reason, user=request.user
            )
        except CashDrawerDisabled as exc:
            return Response(
                error_envelope(code="cash_drawer_disabled", message=str(exc), request_id=rid),
                status=status.HTTP_409_CONFLICT,
            )
        audit_request(
            request,
            action="cash_drawer.open",
            object_type="PrintJob",
            object_id=str(job.id),
            approver=approver,
            payload={
                "reason": reason,
                "branch_id": str(branch_id) if branch_id else "",
                "print_job_id": str(job.id),
            },
        )
    return Response(
        envelope(
            data={"print_job_id": str(job.id), "status": job.status, "reason": reason},
            request_id=rid,
        ),
        status=status.HTTP_201_CREATED,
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
    """Shop staff: print timeout, which slips print (bill / KOT switches), cash drawer."""
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_staff_user(request, rid)
    if auth_err:
        return auth_err

    if request.method == "PATCH":
        ser = PrintSettingsUpdateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        drawer_keys = {"cash_drawer_enabled", "drawer_pin"} & set(data)
        tenant_keys = [k for k in _TENANT_PRINT_KEYS if k in data]
        if not tenant_keys and not drawer_keys:
            return Response(
                error_envelope(
                    code="validation_error",
                    message=(
                        "Send print_job_timeout_seconds, print_bill_on_close, "
                        "print_kot_on_send or a cash drawer setting"
                    ),
                    request_id=rid,
                ),
                status=status.HTTP_400_BAD_REQUEST,
            )
        if tenant_keys:
            before = {k: getattr(tenant, k) for k in tenant_keys}
            if "print_job_timeout_seconds" in data:
                seconds = max(5, min(int(data["print_job_timeout_seconds"]), 600))
                tenant.print_job_timeout_seconds = seconds
            for key in ("print_bill_on_close", "print_kot_on_send"):
                if key in data:
                    setattr(tenant, key, data[key])
            tenant.save(update_fields=tenant_keys)
            audit_request(
                request,
                action="print.settings.update",
                object_type="tenant",
                object_id=str(tenant.id),
                before=before,
                after={k: getattr(tenant, k) for k in tenant_keys},
                only_if_changed=True,
            )
        if drawer_keys:
            try:
                row, before, after = update_branch_print_settings(
                    tenant=tenant,
                    branch_id=data.get("branch_id"),
                    cash_drawer_enabled=data.get("cash_drawer_enabled"),
                    drawer_pin=data.get("drawer_pin"),
                )
            except PrintConfigError as exc:
                return _config_error(exc, rid)
            audit_request(
                request,
                action="print.settings.update",
                object_type="Branch",
                object_id=str(row.branch_id),
                before=before,
                after=after,
                only_if_changed=True,
            )

    return Response(
        envelope(
            data={
                "print_job_timeout_seconds": print_job_timeout_seconds(tenant),
                "print_bill_on_close": tenant.print_bill_on_close,
                "print_kot_on_send": tenant.print_kot_on_send,
                # Read-only here: superadmin sets copies (print-jobs.md § Copies).
                "print_copies": print_copies(tenant),
                "branches": branch_settings_rows(tenant),
            },
            request_id=rid,
        )
    )
