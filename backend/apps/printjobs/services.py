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


def enqueue_kot_if_enabled(
    *, tenant: Tenant, order: Order, lines: list[OrderLine]
) -> PrintJob | None:
    if not getattr(tenant, "print_kot_on_send", True):
        return None
    payload = {
        "order_number": order.number,
        "table_label": order.table_label or "Takeaway",
        "lines": [
            {
                "name": line.name_snapshot,
                "quantity": str(line.quantity),
                "seat": getattr(line, "seat", "") or "",
                "kitchen_note": (line.kitchen_note or "")[:40],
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
