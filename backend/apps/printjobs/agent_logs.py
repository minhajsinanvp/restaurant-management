"""Print app log uploads + printer trouble for Superadmin.

See docs/v2/types/print-jobs.md § Print app log + printer trouble (agent 1.2.6).
"""
from __future__ import annotations

import re
from datetime import timedelta
from typing import Any, Iterable
from uuid import UUID

from django.db import transaction
from django.db.models import Count, Min, OuterRef, Q, Subquery
from django.utils import timezone
from django.utils.text import slugify

from apps.core.models import Tenant
from apps.printjobs.models import PrintAgent, PrintAgentLog, PrintJob

LOG_MAX_CHARS = 262_144  # 256 KiB; the END of the log is kept
LOG_KEEP_PER_AGENT = 10
LOG_KEEP_DAYS = 30
LOG_RATE_LIMIT = 6  # uploads per agent per LOG_RATE_WINDOW
LOG_RATE_WINDOW = timedelta(minutes=10)
FREEZE_REASONS = (
    PrintAgentLog.Reason.RESTARTED_AFTER_FREEZE,
    PrintAgentLog.Reason.CRASH,
)
TROUBLE_FAILED_MIN = 3
TROUBLE_FAILED_WINDOW = timedelta(minutes=30)
TROUBLE_RESTART_WINDOW = timedelta(hours=24)
TROUBLE_ERROR_MAX = 200
MASK = "***"

# Order matters: a whole ``Authorization:`` header first (its value may be ``PrintAgent x``).
_AUTH_HEADER = re.compile(r"(?im)(\bauthorization\b[\"']?\s*[:=]\s*)[^\r\n]*")
_PRINT_AGENT = re.compile(r"(?i)(\bPrintAgent\s+)(?!\*\*\*)[^\s\"',;]+")
# token: abc / "token": "abc" / print_agent_token=abc — values of 8+ chars (a bill's
# "Token: 6" stays readable). Starts only at a word start with a bounded prefix: an
# unbounded ``[A-Za-z_]*token`` is O(n^2) on a 256 KiB run of letters.
_TOKEN_VALUE = re.compile(
    r"(?i)(?<![A-Za-z0-9_])([A-Za-z_]{0,40}token[\"']?\s*[:=]\s*)([\"']?)[^\s\"',;}]{8,}"
)


class AgentNotFound(Exception):
    pass


class LogRateLimited(Exception):
    pass


def clean_reason(raw) -> str:
    value = str(raw or "").strip().lower()
    return value if value in PrintAgentLog.Reason.values else PrintAgentLog.Reason.REQUESTED


def mask_secrets(text: str) -> str:
    text = _AUTH_HEADER.sub(lambda m: f"{m.group(1)}{MASK}", text)
    text = _PRINT_AGENT.sub(lambda m: f"{m.group(1)}{MASK}", text)
    text = _TOKEN_VALUE.sub(lambda m: f"{m.group(1)}{m.group(2)}{MASK}", text)
    return text


def clip_log_text(text: str) -> str:
    """Keep the END of the log (the freeze is at the bottom)."""
    return text[-LOG_MAX_CHARS:] if len(text) > LOG_MAX_CHARS else text


def save_agent_log(
    *,
    tenant: Tenant,
    agent_id: str,
    reason: str,
    text: str,
    agent_version: str = "",
) -> PrintAgentLog:
    """Store an uploaded log; prune to the newest 10 per agent and <= 30 days."""
    slug = slugify(agent_id or "")[:64]
    reason = clean_reason(reason)
    body = clip_log_text(mask_secrets(clip_log_text(str(text or ""))))
    now = timezone.now()
    with transaction.atomic():
        agent = (
            PrintAgent.objects.for_tenant(tenant)
            .select_for_update()
            .filter(agent_id=slug)
            .first()
        ) if slug else None
        if agent is None:
            raise AgentNotFound(agent_id)
        recent = PrintAgentLog.objects.for_tenant(tenant).filter(
            agent=agent, created_at__gte=now - LOG_RATE_WINDOW
        ).count()
        if recent >= LOG_RATE_LIMIT:
            raise LogRateLimited(agent_id)
        meta = agent.meta if isinstance(agent.meta, dict) else {}
        log = PrintAgentLog.objects.create(
            tenant=tenant,
            agent=agent,
            reason=reason,
            text=body,
            agent_version=(str(agent_version or "") or agent.agent_version or "")[:32],
            computer=str(meta.get("computer") or "")[:128],
        )
        from apps.printjobs.printer_health import forget_setup_ticks

        transaction.on_commit(lambda: forget_setup_ticks(tenant.id))  # "Log upload" tick
        if reason == PrintAgentLog.Reason.REQUESTED and agent.log_requested_at is not None:
            agent.log_requested_at = None
            agent.save(update_fields=["log_requested_at", "updated_at"])
        prune_agent_logs(tenant=tenant, agent=agent, now=now)
    return log


def prune_agent_logs(*, tenant: Tenant, agent: PrintAgent, now=None) -> int:
    now = now or timezone.now()
    logs = PrintAgentLog.objects.for_tenant(tenant)
    keep = list(
        logs.filter(agent=agent)
        .order_by("-created_at", "-id")
        .values_list("id", flat=True)[:LOG_KEEP_PER_AGENT]
    )
    deleted, _ = logs.filter(
        Q(agent=agent) & ~Q(id__in=keep)
        | Q(created_at__lt=now - timedelta(days=LOG_KEEP_DAYS))
    ).delete()
    return deleted


def request_agent_log(*, tenant: Tenant, agent: PrintAgent) -> PrintAgent:
    agent.log_requested_at = timezone.now()
    agent.save(update_fields=["log_requested_at", "updated_at"])
    return agent


def log_row(log: PrintAgentLog, *, size: int | None = None) -> dict[str, Any]:
    return {
        "id": str(log.id),
        "reason": log.reason,
        "created_at": log.created_at.isoformat(),
        "agent_version": log.agent_version,
        "computer": log.computer,
        "size": size if size is not None else len(log.text or ""),
    }


def agent_log_rows(*, tenant: Tenant, agent: PrintAgent) -> list[dict[str, Any]]:
    """Newest first, without the text (``size`` = characters stored)."""
    from django.db.models.functions import Length

    rows = (
        PrintAgentLog.objects.for_tenant(tenant)
        .filter(agent=agent)
        .annotate(text_size=Length("text"))
        .defer("text")
        .order_by("-created_at", "-id")
    )
    return [log_row(r, size=r.text_size or 0) for r in rows]


def ops_agent_rows(tenant: Tenant, agents: Iterable[PrintAgent]) -> list[dict[str, Any]]:
    """Superadmin agent rows: ``printer_health.agent_rows`` + ``log_requested_at``,
    ``last_log`` and ``failed_30m`` (a fixed number of queries for the whole list)."""
    from apps.printjobs.printer_health import agent_rows

    agents = list(agents)
    rows = agent_rows(tenant, agents)  # + paper, capabilities, warning, self_check, setup
    if not agents:
        return []
    ids = [a.id for a in agents]
    last_logs = {
        r["agent_id"]: r
        for r in PrintAgentLog.objects.for_tenant(tenant)
        .filter(agent_id__in=ids)
        .order_by("agent_id", "-created_at", "-id")
        .distinct("agent_id")
        .values("agent_id", "id", "reason", "created_at")
    }
    since = timezone.now() - TROUBLE_FAILED_WINDOW
    failed = dict(
        PrintJob.objects.for_tenant(tenant)
        .filter(
            status=PrintJob.Status.FAILED,
            created_at__gte=since,
            claimed_by__in=[a.agent_id for a in agents],
        )
        .values("claimed_by")
        .annotate(n=Count("id"))
        .values_list("claimed_by", "n")
    )
    out = []
    for agent, row in zip(agents, rows):
        last = last_logs.get(agent.id)
        out.append(
            {
                **row,
                "log_requested_at": (
                    agent.log_requested_at.isoformat() if agent.log_requested_at else None
                ),
                "last_log": (
                    {
                        "id": str(last["id"]),
                        "reason": last["reason"],
                        "created_at": last["created_at"].isoformat(),
                    }
                    if last
                    else None
                ),
                "failed_30m": failed.get(agent.agent_id, 0),
            }
        )
    return out


def trouble_by_tenant(tenant_ids: Iterable[UUID], *, now=None) -> dict[UUID, dict | None]:
    """``print_agents_summary.trouble`` for many shops in two queries (print-jobs.md
    § Printer trouble). Superadmin only: spans tenants by design."""
    ids = list(tenant_ids)
    if not ids:
        return {}
    now = now or timezone.now()
    failed_qs = PrintJob.objects.filter(
        status=PrintJob.Status.FAILED,
        created_at__gte=now - TROUBLE_FAILED_WINDOW,
    ).exclude(kind=PrintJob.Kind.DRAWER_KICK)
    newest = failed_qs.filter(tenant_id=OuterRef("tenant_id")).order_by("-created_at", "-id")
    failed = {
        r["tenant_id"]: r
        for r in failed_qs.filter(tenant_id__in=ids)
        .values("tenant_id")
        .annotate(
            n=Count("id"),
            since=Min("created_at"),
            last_error=Subquery(newest.values("error_message")[:1]),
            last_claimed_by=Subquery(newest.values("claimed_by")[:1]),
        )
        .order_by()
    }
    restarts = dict(
        PrintAgentLog.objects.filter(
            tenant_id__in=ids,
            reason__in=FREEZE_REASONS,
            created_at__gte=now - TROUBLE_RESTART_WINDOW,
        )
        .values("tenant_id")
        .annotate(first=Min("created_at"))
        .order_by()
        .values_list("tenant_id", "first")
    )
    out: dict[UUID, dict | None] = {}
    for tid in ids:
        f = failed.get(tid)
        n = f["n"] if f else 0
        last_error = (f["last_error"] or "")[:TROUBLE_ERROR_MAX] if f else None
        if n >= TROUBLE_FAILED_MIN:
            silent = (f["last_error"] or "").startswith("Timed out") and not f["last_claimed_by"]
            out[tid] = {
                "kind": "app_silent" if silent else "printer_failing",
                "failed_30m": n,
                "last_error": last_error,
                "since": f["since"].isoformat(),
            }
        elif tid in restarts:
            out[tid] = {
                "kind": "app_restarted",
                "failed_30m": n,
                "last_error": last_error,
                "since": restarts[tid].isoformat(),
            }
        else:
            out[tid] = None
    return out
