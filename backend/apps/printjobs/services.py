"""Enqueue / ack print jobs — see docs/v2/types/print-jobs.md."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from apps.billing.models import Invoice
from apps.core.models import Tenant
from apps.orders.models import Order, OrderLine
from apps.printjobs.models import PrintAgent, PrintJob

# Agent considered live if heartbeat within this window
ONLINE_WINDOW_SECONDS = 45


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def enqueue_print_job(
    *,
    tenant: Tenant,
    kind: str,
    payload: dict[str, Any],
    invoice: Invoice | None = None,
    order: Order | None = None,
    client_uuid: UUID | None = None,
) -> PrintJob:
    if client_uuid is not None:
        existing = (
            PrintJob.objects.for_tenant(tenant)
            .filter(client_uuid=client_uuid)
            .first()
        )
        if existing:
            return existing
    return PrintJob.objects.create(
        tenant=tenant,
        kind=kind,
        status=PrintJob.Status.PENDING,
        payload=_jsonable(payload),
        invoice=invoice,
        order=order,
        client_uuid=client_uuid,
    )


def enqueue_bill_if_enabled(*, tenant: Tenant, invoice: Invoice) -> PrintJob | None:
    if not getattr(tenant, "print_bill_on_close", True):
        return None
    from apps.billing.receipt import build_receipt

    payload = build_receipt(tenant=tenant, invoice=invoice)
    order = invoice.orders.order_by("-created_at").first()
    return enqueue_print_job(
        tenant=tenant,
        kind=PrintJob.Kind.BILL,
        payload=payload,
        invoice=invoice,
        order=order,
    )


def _local_time(tenant: Tenant, dt: datetime | None, fmt: str) -> str:
    if dt is None:
        return ""
    from zoneinfo import ZoneInfo

    try:
        tz = ZoneInfo(tenant.timezone or "Asia/Kolkata")
    except Exception:
        tz = ZoneInfo("Asia/Kolkata")
    return dt.astimezone(tz).strftime(fmt)


def _qty(value) -> str:
    """'1.000' -> '1', '0.500' -> '0.5' (display only)."""
    d = Decimal(value).normalize()
    return f"{d:f}"


KOT_NEW = "new"
KOT_ADDON = "addon"
KOT_CANCEL = "cancel"
_FIRED = (OrderLine.Status.PREPARING, OrderLine.Status.READY, OrderLine.Status.SERVED)


def enqueue_kot_if_enabled(
    *,
    tenant: Tenant,
    order: Order,
    lines: list[OrderLine],
    kot_type: str | None = None,
    reason: str = "",
) -> PrintJob | None:
    """KOT slip. ``kot_type`` None = auto: ``addon`` when this order already went to
    the kitchen (earlier fired lines or an earlier KOT), else ``new``. ``cancel`` is
    sent when fired lines are voided (lines print struck with a negative qty)."""
    if not getattr(tenant, "print_kot_on_send", True):
        return None
    if not lines:
        return None
    prior_kots = PrintJob.objects.for_tenant(tenant).filter(order=order, kind=PrintJob.Kind.KOT)
    if kot_type is None:
        ids = [line.id for line in lines]
        fired_before = (
            order.lines.exclude(id__in=ids).filter(status__in=_FIRED).exists()
            or any(
                (job.payload or {}).get("kot_type") != KOT_CANCEL
                for job in prior_kots.only("payload")
            )
        )
        kot_type = KOT_ADDON if fired_before else KOT_NEW
    cancelled = kot_type == KOT_CANCEL
    now = timezone.now()
    payload = {
        "order_number": order.number,
        "table_label": order.table_label or "Takeaway",
        "kot_type": kot_type,
        "is_addon": kot_type == KOT_ADDON,
        "kot_seq": prior_kots.count() + 1,
        "sent_at": now,
        "sent_at_local": _local_time(tenant, now, "%I:%M %p"),
        "reason": (reason or "")[:120] if cancelled else "",
        "lines": [
            {
                "name": line.name_snapshot,
                "quantity": _qty(line.quantity),
                "seat": getattr(line, "seat", "") or "",
                "kitchen_note": (line.kitchen_note or "")[:40],
                "cancelled": cancelled,
            }
            for line in lines
        ],
    }
    return enqueue_print_job(
        tenant=tenant,
        kind=PrintJob.Kind.KOT,
        payload=payload,
        order=order,
    )


def enqueue_cancel_kot_if_fired(
    *, tenant: Tenant, order: Order, lines: list[OrderLine], was_status: dict | None = None,
    reason: str = "",
) -> PrintJob | None:
    """CANCEL KOT for lines the kitchen already received (``was_status``: id -> old status)."""
    was_status = was_status or {}
    fired = [ln for ln in lines if was_status.get(ln.id, ln.status) in _FIRED]
    if not fired:
        return None
    return enqueue_kot_if_enabled(
        tenant=tenant, order=order, lines=fired, kot_type=KOT_CANCEL, reason=reason
    )


def enqueue_credit_note_if_enabled(*, tenant: Tenant, note) -> PrintJob | None:
    """Credit note slip on the bill printer (same switch as bills)."""
    if not getattr(tenant, "print_bill_on_close", True):
        return None
    from apps.fiscal.receipt import build_credit_note_receipt

    payload = build_credit_note_receipt(note)
    payload.setdefault("timezone", tenant.timezone or "Asia/Kolkata")
    payload.setdefault(
        "issued_at_local", _local_time(tenant, note.issued_at, "%d-%m-%Y %I:%M %p")
    )
    payload.setdefault("shop_name", tenant.name)
    return enqueue_print_job(
        tenant=tenant,
        kind=PrintJob.Kind.CREDIT_NOTE,
        payload=payload,
        invoice=note.invoice,
    )


def enqueue_z_report_if_enabled(*, tenant: Tenant, z_report) -> PrintJob | None:
    """Z report slip at day close (payload = the immutable ``ZReport.snapshot``)."""
    if not getattr(tenant, "print_bill_on_close", True):
        return None
    payload = dict(z_report.snapshot or {})
    session = payload.get("session") or {}
    close = payload.get("close") or {}
    fmt = "%d-%m-%Y %I:%M %p"

    def _loc(iso):
        if not iso:
            return ""
        return _local_time(tenant, datetime.fromisoformat(str(iso)), fmt)

    # Printer-ready local times (agent need not ship tz data).
    payload["local_times"] = {
        "opened_at": _loc(session.get("opened_at")),
        "period_end": _loc(session.get("period_end")),
        "closed_at": _loc(close.get("closed_at")),
        "generated_at": _loc(payload.get("generated_at")),
    }
    return enqueue_print_job(
        tenant=tenant,
        kind=PrintJob.Kind.Z_REPORT,
        payload=payload,
    )


@transaction.atomic
def ack_print_job(
    *,
    tenant: Tenant,
    job: PrintJob,
    status: str,
    error_message: str = "",
    device_label: str = "",
) -> PrintJob:
    if job.tenant_id != tenant.id:
        raise ValueError("Tenant mismatch")
    if status not in (
        PrintJob.Status.PRINTED,
        PrintJob.Status.FAILED,
        PrintJob.Status.CANCELLED,
        PrintJob.Status.PRINTING,
    ):
        raise ValueError("Invalid ack status")
    job.status = status
    if error_message:
        job.error_message = error_message[:512]
    if device_label:
        job.device_label = device_label[:128]
    if status == PrintJob.Status.PRINTED:
        job.printed_at = timezone.now()
    job.save(
        update_fields=[
            "status",
            "error_message",
            "device_label",
            "printed_at",
            "updated_at",
        ]
    )
    return job


def upsert_agent_heartbeat(
    *,
    tenant: Tenant,
    agent_id: str,
    device_label: str = "",
    transport: str = "",
    os_name: str = "",
    agent_version: str = "",
    printer_status: str = "online",
    meta: dict[str, Any] | None = None,
) -> PrintAgent:
    agent_id = (agent_id or "").strip().lower()
    if not agent_id:
        raise ValueError("agent_id required")
    now = timezone.now()
    agent, _ = PrintAgent.objects.update_or_create(
        tenant=tenant,
        agent_id=agent_id,
        defaults={
            "device_label": (device_label or "")[:128],
            "transport": (transport or "")[:32],
            "os_name": (os_name or "")[:32],
            "agent_version": (agent_version or "")[:32],
            "printer_status": (printer_status or "online")[:32],
            "meta": meta or {},
            "last_seen": now,
        },
    )
    # Expire backlog while agent is alive so offline gaps don't dump later.
    expire_stale_print_jobs(tenant=tenant)
    return agent


def agent_is_online(agent: PrintAgent, *, now=None) -> bool:
    now = now or timezone.now()
    if not agent.last_seen:
        return False
    return (now - agent.last_seen).total_seconds() <= ONLINE_WINDOW_SECONDS


def print_job_timeout_seconds(tenant: Tenant) -> int:
    raw = int(getattr(tenant, "print_job_timeout_seconds", None) or 15)
    return max(5, min(raw, 600))


def expire_stale_print_jobs(*, tenant: Tenant) -> int:
    """
    Auto-fail pending/printing jobs past the shop timeout so a returning
    agent only sees fresh work (not a backlog dump).
    """
    seconds = print_job_timeout_seconds(tenant)
    cutoff = timezone.now() - timedelta(seconds=seconds)
    stale = PrintJob.objects.for_tenant(tenant).filter(
        status__in=(PrintJob.Status.PENDING, PrintJob.Status.PRINTING),
        queued_at__lt=cutoff,
    )
    msg = f"Timed out after {seconds}s waiting for printer"
    return stale.update(
        status=PrintJob.Status.FAILED,
        error_message=msg[:512],
        updated_at=timezone.now(),
    )


def list_agent_pending_jobs(*, tenant: Tenant, limit: int = 10) -> list[PrintJob]:
    """Expire stale first; return only still-eligible pending (oldest first)."""
    expire_stale_print_jobs(tenant=tenant)
    seconds = print_job_timeout_seconds(tenant)
    cutoff = timezone.now() - timedelta(seconds=seconds)
    return list(
        PrintJob.objects.for_tenant(tenant)
        .filter(status=PrintJob.Status.PENDING, queued_at__gte=cutoff)
        .order_by("queued_at")[:limit]
    )


@transaction.atomic
def retry_print_jobs(*, tenant: Tenant, job_ids: list[UUID] | None = None) -> list[PrintJob]:
    """
    Re-queue failed jobs for another agent attempt (fresh queued_at).
    If job_ids is None, retry all failed for the tenant (capped).
    """
    qs = PrintJob.objects.for_tenant(tenant).filter(status=PrintJob.Status.FAILED)
    if job_ids is not None:
        qs = qs.filter(pk__in=job_ids)
    else:
        qs = qs.order_by("-queued_at")[:100]
    now = timezone.now()
    updated: list[PrintJob] = []
    for job in qs:
        job.status = PrintJob.Status.PENDING
        job.error_message = ""
        job.device_label = ""
        job.printed_at = None
        job.queued_at = now
        job.save(
            update_fields=[
                "status",
                "error_message",
                "device_label",
                "printed_at",
                "queued_at",
                "updated_at",
            ]
        )
        updated.append(job)
    return updated
