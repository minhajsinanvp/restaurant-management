from __future__ import annotations

import uuid

from django.db.models import prefetch_related_objects
from django.utils.text import slugify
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
    PrintAgentLogUploadSerializer,
    PrintAgentSerializer,
    PrintJobAckSerializer,
    PrintJobSerializer,
    PrintStationSerializer,
)
from apps.printjobs.printer_health import (
    agent_rows,
    backup_job_refs,
    clean_days,
    heartbeat_extras,
    new_roll,
    paper_state,
    paper_use,
)
from apps.printjobs.services import (
    CashDrawerDisabled,
    ack_print_job,
    branch_settings_rows,
    claim_agent_jobs,
    clean_paper_mm,
    effective_stations,
    expire_stale_print_jobs_now_and_then,
    open_cash_drawer,
    poll_done,
    poll_nothing_waiting,
    poll_stamp,
    print_copies,
    print_job_timeout_seconds,
    printers_on,
    remember_agent_auth,
    failed_kitchen_slips,
    kot_gaps,
    reprint_kitchen_slip,
    retry_print_jobs,
    touch_agent_poll,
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
MANAGED_BY_SUPPORT_MESSAGE = "Printer setup is managed by MeelMate support."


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


def _managed_by_support(rid):
    """Shop lockdown (print-jobs.md § Printer map): printer setup is superadmin-only, for
    every shop role. Reads, retry and drawer open stay with the shop."""
    return Response(
        error_envelope(
            code="managed_by_support", message=MANAGED_BY_SUPPORT_MESSAGE, request_id=rid
        ),
        status=status.HTTP_403_FORBIDDEN,
    )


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
        # Nothing pending in the shop since this app's last full poll → [] from the cache,
        # no database (print-jobs.md § Poll shortcut).
        poll_id = slugify(params.get("agent_id") or "")[:64]
        if poll_nothing_waiting(tenant_id=tenant.id, agent_id=poll_id):
            return Response(envelope(data=[], request_id=rid))
        stamp = poll_stamp(tenant.id) if poll_id else None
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
        if not printers_on(tenant):
            # Printers switched off (plan-modules.md): the app stays registered (a new one
            # has just turned the switch on above) but gets nothing, not even old jobs.
            return Response(envelope(data=[], request_id=rid))
        kinds = _csv(params.get("kinds")) if params.get("kinds") else None
        if kind:
            kinds = [k for k in (kinds or [kind]) if k == kind]
            if not kinds:
                return Response(envelope(data=[], request_id=rid))
        jobs = claim_agent_jobs(tenant=tenant, agent=agent, kinds=kinds, limit=limit)
        poll_done(tenant=tenant, agent_id=poll_id, stamp=stamp, claimed=len(jobs))
        if poll_id:
            # Token + shop status passed above: later idle polls skip the shop lookup.
            remember_agent_auth(tenant=tenant, token=str(request.auth or ""))
        return Response(
            envelope(
                data=PrintJobSerializer(jobs, many=True, context={"request": request}).data,
                request_id=rid,
            )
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
    expire_stale_print_jobs_now_and_then(tenant=tenant)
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
    jobs = list(qs[:limit])
    # § 4. Backup printer: each bill / credit note carries the copy sent to the backup.
    context = {"request": request, "backup_jobs": backup_job_refs(tenant.id, jobs)}
    return Response(
        envelope(data=PrintJobSerializer(jobs, many=True, context=context).data, request_id=rid)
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
            paper_used_mm=ser.validated_data.get("paper_used_mm"),
            route=ser.validated_data.get("route"),
        )
    except ValueError as exc:
        return Response(
            error_envelope(code="print_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    context = {"backup_jobs": backup_job_refs(tenant.id, [job])}
    return Response(envelope(data=PrintJobSerializer(job, context=context).data, request_id=rid))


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
    # 0.8.0 app prints on the superadmin paper (58 | 80; null = its config) — § Paper width.
    # 0.10.0 app shows what each printer prints, read-only (Superadmin sets it).
    # The printer's stations, loaded once for the reply, `prints` and `setup` (§ Lighter
    # heartbeat): was ~8 station queries a beat.
    prefetch_related_objects([agent], "stations")
    stations = effective_stations(agent)
    body = {
        **PrintAgentSerializer(agent, context={"_effective": {agent.pk: stations}}).data,
        "shop": {"name": tenant.name, "slug": tenant.slug},
        "paper_mm": clean_paper_mm(agent.paper_mm),
        # 1.2.6 app uploads its log (POST agent/log/) while this is true — § Print app log.
        "send_log": agent.log_requested_at is not None,
        # 1.2.6 paper low + 1.2.7 switches and setup checklist (print-jobs.md).
        # `prints` (0.10.0 app, read-only): what this printer prints, Superadmin's words.
        **heartbeat_extras(tenant, agent, stations=stations),
    }
    return Response(envelope(data=body, request_id=rid))


@api_view(["POST"])
@authentication_classes(_AGENT_OR_STAFF)
@permission_classes([IsTenantMemberOrPrintAgent])
def print_agent_log_upload(request):
    """The print app sends its log file (print-jobs.md § Print app log). Agent token only:
    shop staff → 403. Unknown ``agent_id`` → 404; 6 uploads / agent / 10 min → 429."""
    from apps.printjobs.agent_logs import AgentNotFound, LogRateLimited, save_agent_log

    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid)
    if auth_err:
        return auth_err
    if not getattr(request.user, "is_print_agent", False):
        return Response(
            error_envelope(
                code="print_agent_required",
                message="Print app token required",
                request_id=rid,
            ),
            status=status.HTTP_403_FORBIDDEN,
        )
    ser = PrintAgentLogUploadSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    data = ser.validated_data
    try:
        log = save_agent_log(
            tenant=tenant,
            agent_id=data["agent_id"],
            reason=data.get("reason"),
            text=data.get("text") or "",
            agent_version=data.get("agent_version") or "",
        )
    except AgentNotFound:
        return _not_found("Print agent not found", rid)
    except LogRateLimited:
        return Response(
            error_envelope(
                code="rate_limited",
                message="Too many log uploads from this print app. Try again in 10 minutes.",
                request_id=rid,
            ),
            status=status.HTTP_429_TOO_MANY_REQUESTS,
        )
    return Response(
        envelope(
            data={"id": str(log.id), "created_at": log.created_at.isoformat()},
            request_id=rid,
        ),
        status=status.HTTP_201_CREATED,
    )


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
    # += paper, capabilities, printer_warning, self_check, setup (print-jobs.md 1.2.6 / 1.2.7).
    # The POS pill polls this every 15 s: failed kitchen slips ride along in ``meta`` so the
    # alert costs no extra call (§ Failed slip alert).
    expire_stale_print_jobs_now_and_then(tenant=tenant)
    failed = PrintJobSerializer(
        failed_kitchen_slips(tenant, branch_id=getattr(getattr(request, "branch", None), "id", None)),
        many=True, context={"request": request}
    ).data
    return Response(
        envelope(
            data=agent_rows(tenant, qs),
            request_id=rid,
            meta={"failed_slips": failed},
        )
    )


@api_view(["PATCH", "DELETE"])
@authentication_classes(_STAFF_ONLY)
@permission_classes([tenant_permission(write=Cap.MEMBER)])
def print_agent_detail(request, agent_pk):
    """403 ``managed_by_support`` for every role since 2026-10-18: superadmin assigns print
    apps (``PUT /ops/tenants/<id>/printer-map/``) and removes them
    (``DELETE /ops/tenants/<id>/print-agents/<id>/``)."""
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_staff_user(request, rid)
    if auth_err:
        return auth_err
    return _managed_by_support(rid)


def _not_found(message, rid):
    return Response(
        error_envelope(code="not_found", message=message, request_id=rid),
        status=status.HTTP_404_NOT_FOUND,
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
@permission_classes([tenant_permission(read=Cap.PRINT_JOBS, write=Cap.MEMBER)])
def print_station_list(request):
    """Stations (kitchen / bar / receipt) — list for floor roles. POST 403
    ``managed_by_support`` (superadmin printer map creates them)."""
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

    return _managed_by_support(rid)


@api_view(["PATCH", "DELETE"])
@authentication_classes(_STAFF_ONLY)
@permission_classes([tenant_permission(write=Cap.MEMBER)])
def print_station_detail(request, station_id):
    """403 ``managed_by_support`` for every role (superadmin KOT sections / printer map)."""
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_staff_user(request, rid)
    if auth_err:
        return auth_err
    return _managed_by_support(rid)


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
    try:
        # Raised inside the block so a used approval token rolls back with the failed open.
        with transaction.atomic():
            approver = consume_manager_approval(request, Approval.OPEN_DRAWER)
            job = open_cash_drawer(
                tenant=tenant, branch_id=branch_id, reason=reason, user=request.user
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
    except CashDrawerDisabled as exc:
        # Drawer off, or (managed routing) its Bills printer was removed.
        return Response(
            error_envelope(code="cash_drawer_disabled", message=str(exc), request_id=rid),
            status=status.HTTP_409_CONFLICT,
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
def print_job_reprint(request, job_id):
    """Shop staff: one more copy of a printed kitchen slip, marked REPRINT. Audited."""
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_staff_user(request, rid)
    if auth_err:
        return auth_err
    job = PrintJob.objects.for_tenant(tenant).select_related("station", "order").filter(pk=job_id).first()
    if job is None:
        return Response(
            error_envelope(code="not_found", message="Print job not found", request_id=rid),
            status=status.HTTP_404_NOT_FOUND,
        )
    try:
        client_uuid = uuid.UUID(str(request.data["client_uuid"])) if request.data.get("client_uuid") else None
    except (ValueError, AttributeError):
        return Response(
            error_envelope(
                code="validation_error", message="client_uuid must be a valid UUID", request_id=rid
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    try:
        copy_job = reprint_kitchen_slip(tenant=tenant, job=job, client_uuid=client_uuid)
    except ValueError as exc:
        return Response(
            error_envelope(code="print_error", message=str(exc), request_id=rid),
            status=status.HTTP_400_BAD_REQUEST,
        )
    from apps.audit.services import record_audit

    record_audit(
        action="print.kitchen_slip.reprint",
        tenant=tenant,
        actor=request.user,
        object_type="PrintJob",
        object_id=str(copy_job.id),
        request_id=rid or "",
        payload={
            "reprint_of": str(job.id),
            "order_number": (job.payload or {}).get("order_number", ""),
            "station": job.station.name if job.station else "",
        },
    )
    return Response(
        envelope(data=PrintJobSerializer(copy_job).data, request_id=rid),
        status=status.HTTP_201_CREATED,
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
@permission_classes([tenant_permission(write=Cap.MEMBER)])
def print_settings(request):
    """Shop staff read the print timeout, switches, copies and per-branch drawer. PATCH 403
    ``managed_by_support`` since 2026-10-18: the superadmin printer map sets all of them."""
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_staff_user(request, rid)
    if auth_err:
        return auth_err
    if request.method == "PATCH":
        return _managed_by_support(rid)

    return Response(
        envelope(
            data={
                "print_job_timeout_seconds": print_job_timeout_seconds(tenant),
                "print_bill_on_close": tenant.print_bill_on_close,
                "print_kot_on_send": tenant.print_kot_on_send,
                # Read-only here: superadmin sets copies (print-jobs.md § Copies).
                "print_copies": print_copies(tenant),
                "branches": branch_settings_rows(tenant),
                "kot_gaps": kot_gaps(tenant),
            },
            request_id=rid,
        )
    )


def _agent_only(request, rid):
    """Agent-token endpoints: shop staff → 403 (like ``agent/log/``)."""
    if not getattr(request.user, "is_print_agent", False):
        return Response(
            error_envelope(
                code="print_agent_required", message="Print app token required", request_id=rid
            ),
            status=status.HTTP_403_FORBIDDEN,
        )
    return None


def _agent_from_body(request, tenant, rid):
    from apps.printjobs.models import PrintAgent

    agent_id = slugify(str(request.data.get("agent_id") or ""))[:64]
    if not agent_id:
        return None, Response(
            error_envelope(
                code="validation_error",
                message="agent_id required",
                details={"agent_id": ["This field is required."]},
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    agent = PrintAgent.objects.for_tenant(tenant).filter(agent_id=agent_id).first()
    if agent is None:
        return None, _not_found("Print agent not found", rid)
    return agent, None


@api_view(["POST"])
@authentication_classes(_STAFF_ONLY)
@permission_classes([tenant_permission(write=Cap.PRINT_JOBS)])
def print_agent_new_roll(request, agent_pk):
    """Shop staff "New roll fitted" (print-jobs.md § Paper low): floor roles, not
    ``managed_by_support``. Audited ``print.agent.new_roll { source: staff }``; returns the row."""
    from apps.printjobs.models import PrintAgent

    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_staff_user(request, rid)
    if auth_err:
        return auth_err
    agent = PrintAgent.objects.for_tenant(tenant).filter(pk=agent_pk).first()
    if agent is None:
        return _not_found("Print agent not found", rid)
    new_roll(tenant=tenant, agent=agent, source="staff", actor=request.user, request_id=rid or "")
    agent = PrintAgent.objects.for_tenant(tenant).prefetch_related("stations").get(pk=agent.pk)
    return Response(envelope(data=agent_rows(tenant, [agent])[0], request_id=rid))


@api_view(["POST"])
@authentication_classes(_AGENT_OR_STAFF)
@permission_classes([IsTenantMemberOrPrintAgent])
def print_agent_self_new_roll(request):
    """Tray "New roll fitted": ``{agent_id}`` with the agent token → ``{agent_id, paper}``.
    Audited ``print.agent.new_roll { source: agent }``."""
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid) or _agent_only(request, rid)
    if auth_err:
        return auth_err
    agent, err = _agent_from_body(request, tenant, rid)
    if err:
        return err
    new_roll(tenant=tenant, agent=agent, source="agent", request_id=rid or "")
    return Response(
        envelope(data={"agent_id": agent.agent_id, "paper": paper_state(agent)}, request_id=rid)
    )


@api_view(["POST"])
@authentication_classes(_AGENT_OR_STAFF)
@permission_classes([IsTenantMemberOrPrintAgent])
def print_agent_reprint_event(request):
    """Tray "Reprint last bill" happened (§ 8): ``{agent_id, job_id}`` → 201 ``{recorded: true}``,
    audited ``print.agent.reprint_last``. The job must be a BILL of this shop (else 404)."""
    from apps.audit.services import record_audit

    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_auth(request, rid) or _agent_only(request, rid)
    if auth_err:
        return auth_err
    agent, err = _agent_from_body(request, tenant, rid)
    if err:
        return err
    try:
        job_id = uuid.UUID(str(request.data.get("job_id") or ""))
    except ValueError:
        return Response(
            error_envelope(
                code="validation_error",
                message="job_id must be a valid UUID",
                details={"job_id": ["Must be a valid UUID."]},
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    job = (
        PrintJob.objects.for_tenant(tenant)
        .filter(pk=job_id, kind=PrintJob.Kind.BILL)
        .first()
    )
    if job is None:
        return _not_found("Bill print job not found", rid)
    record_audit(
        action="print.agent.reprint_last",
        tenant=tenant,
        object_type="PrintJob",
        object_id=str(job.pk),
        request_id=rid or "",
        payload={
            "agent_id": agent.agent_id,
            "job_id": str(job.pk),
            "invoice_id": str(job.invoice_id) if job.invoice_id else None,
            "order_id": str(job.order_id) if job.order_id else None,
        },
    )
    return Response(envelope(data={"recorded": True}, request_id=rid), status=status.HTTP_201_CREATED)


@api_view(["GET"])
@authentication_classes(_STAFF_ONLY)
@permission_classes([tenant_permission(read=Cap.REPORTING_READ)])
def print_paper_use(request):
    """Paper used per printer per day (§ 5): owner / manager. ``?days=1..31`` (default 7)."""
    tenant, err = _require_tenant(request)
    if err:
        return err
    rid = getattr(request, "request_id", None)
    auth_err = _require_staff_user(request, rid)
    if auth_err:
        return auth_err
    try:
        days = clean_days(request.query_params.get("days"))
    except ValueError as exc:
        return Response(
            error_envelope(
                code="validation_error", message=str(exc), details={"days": [str(exc)]},
                request_id=rid,
            ),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(envelope(data=paper_use(tenant, days=days), request_id=rid))
