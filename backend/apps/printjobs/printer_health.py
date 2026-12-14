"""Paper low, printer check, 1.2.7 switches, setup checklist, backup printer, paper use.

Contract: docs/v2/types/print-jobs.md § Paper low + printer check (agent 1.2.6) and
§ Printer setup checklist + 1.2.7 extras (agent 1.2.7).

Every agent row builder (staff list, ops list, printer map, heartbeat) gets its extras from
``AgentExtras`` — one object per shop, a fixed number of queries for any number of printers.
"""
from __future__ import annotations

import hashlib
import math
import uuid
from datetime import datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable
from zoneinfo import ZoneInfo

from django.core.cache import cache
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from apps.core.models import Tenant
from apps.printjobs.models import (
    BranchPrintSettings,
    PrintAgent,
    PrintAgentLog,
    PrintJob,
    PrintStation,
)

# --- paper ---------------------------------------------------------------------------

PAPER_SENSOR_STATES = ("near_end", "ok", "out", "no_answer")
ROLL_LENGTH_MIN = Decimal("5")
ROLL_LENGTH_MAX = Decimal("300")
PAPER_LOW_BILLS_MIN = 1
PAPER_LOW_BILLS_MAX = 50
DEFAULT_ROLL_M = {58: 25, 80: 50}
BILL_SAMPLES = 20
BILL_SAMPLES_MIN = 3
PAPER_USED_MAX_MM = 100_000  # one slip; anything longer is a bad ack
PRINTER_WARNING_MAX = 120


def _meta(agent: PrintAgent) -> dict:
    return agent.meta if isinstance(agent.meta, dict) else {}


def paper_sensor(agent: PrintAgent) -> str | None:
    value = _meta(agent).get("paper_sensor")
    return value if value in PAPER_SENSOR_STATES else None


def capabilities(agent: PrintAgent) -> dict | None:
    """``meta.capabilities`` from the print app's printer check (null = not checked)."""
    caps = _meta(agent).get("capabilities")
    return caps if isinstance(caps, dict) and caps else None


def _caps_paper_mm(agent: PrintAgent) -> int | None:
    value = (capabilities(agent) or {}).get("paper_mm")
    return value if value in (58, 80) else None


def agent_paper_width(agent: PrintAgent) -> int | None:
    """Superadmin's paper, else the printer check's ruler answer, else what the app says."""
    from apps.printjobs.services import reported_paper_mm

    if agent.paper_mm in (58, 80):
        return agent.paper_mm
    return _caps_paper_mm(agent) or reported_paper_mm(agent)


def effective_roll_m(agent: PrintAgent) -> float:
    if agent.roll_length_m is not None:
        return float(agent.roll_length_m)
    return float(DEFAULT_ROLL_M.get(agent_paper_width(agent) or 80, 50))


def paper_state(agent: PrintAgent) -> dict | None:
    """``PaperState`` (null when the warning is off)."""
    if not agent.paper_low_enabled:
        return None
    roll_m = effective_roll_m(agent)
    roll_mm = roll_m * 1000
    used = max(0, int(agent.roll_used_mm or 0))
    used_pct = max(0, min(100, round(used * 100 / roll_mm))) if roll_mm > 0 else None
    bills_left = None
    if agent.avg_bill_mm:
        bills_left = max(0, math.floor((roll_mm - used) / agent.avg_bill_mm))
    sensor = paper_sensor(agent)
    sensor_low = sensor in ("near_end", "out")
    counter_low = bills_left is not None and bills_left <= agent.paper_low_bills
    return {
        "enabled": True,
        "low": sensor_low or counter_low,
        "source": "sensor" if sensor_low else ("counter" if counter_low else None),
        "bills_left": bills_left,
        "used_pct": used_pct,
        "roll_length_m": int(roll_m) if roll_m == int(roll_m) else roll_m,
        "roll_started_at": agent.roll_started_at.isoformat() if agent.roll_started_at else None,
        "sensor": sensor,
    }


def new_roll(
    *, tenant: Tenant, agent: PrintAgent, source: str, actor=None, request_id: str = ""
) -> PrintAgent:
    """"New roll fitted": counter back to 0. Audited ``print.agent.new_roll { source }``."""
    from apps.audit.services import record_audit

    agent.roll_started_at = timezone.now()
    agent.roll_used_mm = 0
    agent.save(update_fields=["roll_started_at", "roll_used_mm", "updated_at"])
    record_audit(
        action="print.agent.new_roll",
        tenant=tenant,
        actor=actor if getattr(actor, "pk", None) else None,
        object_type="PrintAgent",
        object_id=str(agent.pk),
        request_id=request_id or "",
        payload={"source": source, "agent_id": agent.agent_id},
    )
    return agent


def sensor_changed(*, tenant: Tenant, agent: PrintAgent, before: str | None) -> bool:
    """Auto new roll: the sensor went ``out`` → ``ok`` / ``near_end``."""
    now_state = paper_sensor(agent)
    if before == "out" and now_state in ("ok", "near_end"):
        new_roll(tenant=tenant, agent=agent, source="sensor")
        return True
    return False


def feed_paper_counter(*, tenant: Tenant, job: PrintJob, paper_used_mm: int) -> None:
    """A ``printed`` ack's slip length → the claiming printer's roll counter (+ the BILL
    average). Called once per job (the first ``printed`` ack)."""
    if not paper_used_mm or paper_used_mm <= 0 or not job.claimed_by:
        return
    with transaction.atomic():
        agent = (
            PrintAgent.objects.for_tenant(tenant)
            .select_for_update()
            .filter(agent_id=job.claimed_by)
            .first()
        )
        if agent is None:
            return
        agent.roll_used_mm = int(agent.roll_used_mm or 0) + int(paper_used_mm)
        fields = ["roll_used_mm", "updated_at"]
        if job.kind == PrintJob.Kind.BILL:
            samples = [int(x) for x in (agent.bill_mm_samples or []) if isinstance(x, int)]
            samples = (samples + [int(paper_used_mm)])[-BILL_SAMPLES:]
            agent.bill_mm_samples = samples
            agent.avg_bill_mm = (
                round(sum(samples) / len(samples)) if len(samples) >= BILL_SAMPLES_MIN else None
            )
            fields += ["bill_mm_samples", "avg_bill_mm"]
        agent.save(update_fields=fields)


def printer_warning(agent: PrintAgent) -> str:
    return str(_meta(agent).get("printer_warning") or "")[:PRINTER_WARNING_MAX]


def self_check(agent: PrintAgent) -> dict | None:
    raw = _meta(agent).get("self_check")
    if not isinstance(raw, dict) or not raw.get("at"):
        return None
    problems = raw.get("problems")
    problems = [str(p)[:120] for p in problems if p][:10] if isinstance(problems, list) else []
    return {"at": str(raw.get("at")), "ok": raw.get("ok") is True, "problems": problems}


def backup_route_out(agent: PrintAgent) -> dict | None:
    """Heartbeat ``backup_route``: the saved route, null when off."""
    if not agent.backup_route_enabled or not isinstance(agent.backup_route, dict):
        return None
    return agent.backup_route


def network_routes(agent: PrintAgent) -> list[dict]:
    """``capabilities.connections`` network entries as ``{transport, host, port}``."""
    out: list[dict] = []
    for conn in (capabilities(agent) or {}).get("connections") or []:
        if not isinstance(conn, dict) or str(conn.get("transport") or "").lower() != "network":
            continue
        route = parse_route_address(str(conn.get("address") or ""))
        if route and route not in out:
            out.append(route)
    return out


def parse_route_address(address: str) -> dict | None:
    address = address.strip()
    if not address:
        return None
    host, _, port = address.rpartition(":") if address.count(":") == 1 else (address, "", "")
    if not host:
        host, port = address, ""
    try:
        port_n = int(port) if port else 9100
    except ValueError:
        return None
    if not (0 < port_n < 65536):
        return None
    return {"transport": "network", "host": host, "port": port_n}


def clean_route(raw: Any) -> dict | None:
    """``{transport: network, host, port}`` → normalised; ValueError when malformed."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("backup_route must be an object or null.")
    if str(raw.get("transport") or "network").lower() != "network":
        raise ValueError("backup_route.transport must be network.")
    host = str(raw.get("host") or "").strip()
    port = raw.get("port", 9100)
    if not host or isinstance(port, bool) or not isinstance(port, int) or not (0 < port < 65536):
        raise ValueError("backup_route needs a host and a port (1-65535).")
    return {"transport": "network", "host": host, "port": port}


def clean_roll_length(raw: Any) -> Decimal | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, bool):
        raise ValueError
    try:
        value = Decimal(str(raw)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError from exc
    if not (ROLL_LENGTH_MIN <= value <= ROLL_LENGTH_MAX):
        raise ValueError
    return value


def roll_length_out(agent: PrintAgent):
    if agent.roll_length_m is None:
        return None
    value = float(agent.roll_length_m)
    return int(value) if value == int(value) else value


# --- setup checklist -----------------------------------------------------------------

SETUP_LABELS = {
    "connected": "Print app connected",
    "prints": "What it prints",
    "paper_width": "Paper width",
    "sensors": "Printer check",
    "cutter": "Paper cutter",
    "drawer": "Cash drawer",
    "paper_low": "Paper low warning",
    "backup_route": "WiFi backup",
    "backup_printer": "Backup printer",
    "buzzer": "KOT beep",
    "logo": "Logo on bills",
    "log_upload": "Log upload",
    "self_check": "Morning self-check",
}
CONNECTED_WINDOW = timedelta(hours=24)

# The "Log upload" and "Logo on bills" setup ticks search the shop's whole log / printed-bill
# history. The printer list behind the POS printer pill asks every 15 s (3 s offline), so the
# answer is kept in the cache for 10 minutes and dropped the moment a log arrives or a logo
# bill prints (call audit 2026-12-03; print-jobs.md § Printer setup checklist).
SETUP_TICKS_TTL = 600


def _ticks_version_key(tenant_id) -> str:
    return f"mm:pj:ticksv:{tenant_id}"


def forget_setup_ticks(tenant_id) -> None:
    """A log arrived or a logo bill printed: the next printer list searches again."""
    try:
        cache.delete(_ticks_version_key(tenant_id))
    except Exception:  # the cache must never stop a print or a log upload
        pass


def _setup_ticks(
    tenant: Tenant, agents: list[PrintAgent], *, logo_on: bool
) -> tuple[set, set[str]]:
    """(agent pks that ever sent a log, agent ids that ever printed a logo bill)."""
    ids = sorted(str(a.id) for a in agents)
    key = None
    try:
        version = cache.get(_ticks_version_key(tenant.id))
        if version is None:
            version = uuid.uuid4().hex
            cache.set(_ticks_version_key(tenant.id), version, SETUP_TICKS_TTL)
        sig = hashlib.sha1(("|".join(ids) + f"|{int(logo_on)}").encode()).hexdigest()[:16]
        key = f"mm:pj:ticks:{tenant.id}:{version}:{sig}"
        kept = cache.get(key)
        if kept is not None:
            return {uuid.UUID(x) for x in kept[0]}, set(kept[1])
    except Exception:
        key = None
    logged = set(
        PrintAgentLog.objects.for_tenant(tenant)
        .filter(agent_id__in=[a.id for a in agents])
        .values_list("agent_id", flat=True)
        .distinct()
    )
    logo_printed: set[str] = set()
    if logo_on:
        logo_printed = set(
            PrintJob.objects.for_tenant(tenant)
            .filter(
                kind=PrintJob.Kind.BILL,
                status=PrintJob.Status.PRINTED,
                claimed_by__in=[a.agent_id for a in agents],
                payload__logo__url__isnull=False,
            )
            .values_list("claimed_by", flat=True)
            .distinct()
        )
    if key is not None:
        try:
            cache.set(key, ([str(x) for x in logged], sorted(logo_printed)), SETUP_TICKS_TTL)
        except Exception:
            pass
    return logged, logo_printed


class AgentExtras:
    """Per-shop context for the extra agent fields; queries run once, lazily."""

    def __init__(
        self, tenant: Tenant, agents: Iterable[PrintAgent], *, now=None, preloaded: dict | None = None
    ):
        self.tenant = tenant
        self.agents = list(agents)
        self.now = now or timezone.now()
        self._loaded = False
        if preloaded is not None:  # setup_todo_by_tenant: loaded for many shops at once
            self._loaded = True
            self.__dict__.update(preloaded)
            self.station_by_id = {s.id: s for s in self.stations}
            self.logo_on = bool(tenant.bill_logo_enabled and tenant.bill_logo)
            self.tz = _tenant_tz(tenant)

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        tenant = self.tenant
        self.stations = list(PrintStation.objects.for_tenant(tenant).select_related("branch"))
        self.station_by_id = {s.id: s for s in self.stations}
        self.drawer_branches = set(
            BranchPrintSettings.objects.for_tenant(tenant)
            .filter(cash_drawer_enabled=True)
            .values_list("branch_id", flat=True)
        )
        self.agent_count = PrintAgent.objects.for_tenant(tenant).count()
        self.logo_on = bool(tenant.bill_logo_enabled and tenant.bill_logo)
        self.logged, self.logo_printed = _setup_ticks(tenant, self.agents, logo_on=self.logo_on)
        self.tz = _tenant_tz(tenant)

    # What the printer prints, without a query per printer (agent.stations prefetched or not).
    def effective(self, agent: PrintAgent) -> list[PrintStation]:
        self._load()
        if agent.prints_nothing:
            return []
        assigned = [self.station_by_id[s.id] for s in agent.stations.all() if s.id in self.station_by_id]
        if assigned:
            return assigned
        codes = {str(c) for c in (agent.declared_stations or []) if c}
        if not codes:
            return []
        return [
            s for s in self.stations
            if s.code in codes and (not agent.branch_code or s.branch.code == agent.branch_code)
        ]

    def mode(self, agent: PrintAgent) -> str:
        if agent.prints_nothing:
            return "nothing"
        return "set" if self.effective(agent) else "default"

    def prints_bills(self, agent: PrintAgent) -> bool:
        mode = self.mode(agent)
        return mode == "default" or any(s.is_receipt for s in self.effective(agent))

    def prints_kot(self, agent: PrintAgent) -> bool:
        mode = self.mode(agent)
        return mode == "default" or any(not s.is_receipt for s in self.effective(agent))

    def drawer_on(self, agent: PrintAgent) -> bool:
        receipts = [s for s in self.effective(agent) if s.is_receipt]
        if receipts:
            return any(s.branch_id in self.drawer_branches for s in receipts)
        return bool(self.drawer_branches)  # catch-all printer

    def setup(self, agent: PrintAgent) -> dict:
        self._load()
        caps = capabilities(agent) or {}
        steps: list[dict] = []

        def step(key: str, state: str, hint: str = "") -> None:
            steps.append({"key": key, "label": SETUP_LABELS[key], "state": state, "hint": hint})

        seen = max((t for t in (agent.last_seen, agent.last_poll_at) if t), default=None)
        if seen and self.now - seen <= CONNECTED_WINDOW:
            step("connected", "done")
        else:
            step("connected", "todo", "Start the print app on the shop computer.")

        mode = self.mode(agent)
        if mode in ("set", "nothing"):
            step("prints", "done")
        else:
            step("prints", "todo", "Not set up yet: pick what this printer prints.")

        # Superadmin's, the ruler answer, or the paper the print app already prints on.
        if agent_paper_width(agent):
            step("paper_width", "done")
        else:
            step("paper_width", "todo", "Set the paper width (58 or 80 mm).")

        if caps.get("checked_at"):
            step("sensors", "done")
        else:
            step("sensors", "todo", "Run Check printer in the print app.")

        cutter = caps.get("cutter")
        if cutter == "yes":
            step("cutter", "done")
        elif cutter == "no":
            step("cutter", "na", "No cutter on this printer.")
        else:
            step("cutter", "todo", "Check printer: did the paper cut?")

        bills = mode != "nothing" and self.prints_bills(agent)
        if bills:
            drawer = caps.get("drawer")
            if drawer == "no" or not self.drawer_on(agent):
                step("drawer", "na", "No cash drawer.")
            elif drawer == "yes":
                step("drawer", "done")
            else:
                step("drawer", "todo", "Check printer: open the cash drawer.")

        if not agent.paper_low_enabled:
            step("paper_low", "na", "Paper low warning is switched off.")
        elif (
            caps.get("paper_sensor") == "near_end"
            or agent.roll_length_m is not None
            or agent_paper_width(agent)
        ):
            step("paper_low", "done")
        else:
            step("paper_low", "todo", "Set the roll length or the paper width.")

        routes = network_routes(agent)
        if agent.backup_route_enabled and backup_route_out(agent):
            step("backup_route", "done")
        elif not routes:
            step("backup_route", "na", "No WiFi / network connection found on this printer.")
        else:
            step("backup_route", "todo", "This printer also has WiFi: turn on backup.")

        if self.agent_count <= 1:
            step("backup_printer", "na", "The shop has one printer.")
        elif not bills:
            # Copies are only made for bills / credit notes (never KOT).
            step("backup_printer", "na", "This printer does not print bills.")
        elif agent.backup_printer_id:
            step("backup_printer", "done")
        else:
            step("backup_printer", "todo", "Pick another printer to print bills when this one fails.")

        if mode != "nothing" and self.prints_kot(agent):
            if caps.get("buzzer") in ("yes", "no", "none"):
                step("buzzer", "done")
            else:
                step("buzzer", "todo", "Check printer: beep test.")
        else:
            step("buzzer", "na", "Prints no KOT.")

        if not self.logo_on:
            step("logo", "na", "Shop logo on bills is off.")
        elif not bills:
            step("logo", "na", "Prints no bills.")
        elif agent.agent_id in self.logo_printed:
            step("logo", "done")
        else:
            step("logo", "todo", "Print one bill to check the logo.")

        if agent.id in self.logged:
            step("log_upload", "done")
        else:
            step("log_upload", "todo", "Press Get log once to test.")

        check = self_check(agent)
        if not agent.self_check_enabled:
            step("self_check", "na", "Morning self-check is switched off.")
        elif check is None or not self._is_today(check["at"]):
            step("self_check", "todo", "Waiting for today's printer check.")
        elif check["ok"] and not check["problems"]:
            step("self_check", "done")
        else:
            step("self_check", "todo", ", ".join(check["problems"]) or "Printer check found a problem.")

        todo = sum(1 for s in steps if s["state"] == "todo")
        return {
            "all_set": todo == 0,
            "done": len(steps) - todo,
            "total": len(steps),
            "steps": steps,
        }

    def _is_today(self, at: str) -> bool:
        try:
            when = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
        except ValueError:
            return False
        if timezone.is_naive(when):
            when = timezone.make_aware(when, self.tz)
        return when.astimezone(self.tz).date() == self.now.astimezone(self.tz).date()

    def row(self, agent: PrintAgent) -> dict[str, Any]:
        """Fields every agent row carries (staff, ops, heartbeat)."""
        return {
            "paper": paper_state(agent),
            "capabilities": capabilities(agent),
            "printer_warning": printer_warning(agent),
            "self_check": self_check(agent),
            "setup": self.setup(agent),
        }

    def switches(self, agent: PrintAgent) -> dict[str, Any]:
        """Printer map row: what superadmin sets per printer."""
        return {
            "paper_low_enabled": agent.paper_low_enabled,
            "roll_length_m": roll_length_out(agent),
            "paper_low_bills": agent.paper_low_bills,
            "backup_route_enabled": agent.backup_route_enabled,
            "backup_route": agent.backup_route if isinstance(agent.backup_route, dict) else None,
            "backup_printer_id": str(agent.backup_printer_id) if agent.backup_printer_id else None,
            "self_check_enabled": agent.self_check_enabled,
            "kot_buzzer": agent.kot_buzzer,
            "reprint_last_enabled": agent.reprint_last_enabled,
        }


def _tenant_tz(tenant: Tenant) -> ZoneInfo:
    try:
        return ZoneInfo(tenant.timezone or "Asia/Kolkata")
    except Exception:
        return ZoneInfo("Asia/Kolkata")


def setup_todo_by_tenant(tenants: Iterable[Tenant]) -> dict:
    """``print_agents_summary.setup_todo`` for many shops: to-do steps across each shop's
    printers (null when it has none). Six queries for the whole list."""
    tenants = list(tenants)
    ids = [t.id for t in tenants]
    if not ids:
        return {}
    agents: dict = {}
    for agent in PrintAgent.objects.filter(tenant_id__in=ids).prefetch_related("stations"):
        agents.setdefault(agent.tenant_id, []).append(agent)
    stations: dict = {}
    for station in PrintStation.objects.filter(tenant_id__in=ids).select_related("branch"):
        stations.setdefault(station.tenant_id, []).append(station)
    drawers: dict = {}
    for tid, bid in BranchPrintSettings.objects.filter(
        tenant_id__in=ids, cash_drawer_enabled=True
    ).values_list("tenant_id", "branch_id"):
        drawers.setdefault(tid, set()).add(bid)
    logged = set(
        PrintAgentLog.objects.filter(tenant_id__in=ids).values_list("agent_id", flat=True).distinct()
    )
    logo_ids = [t.id for t in tenants if t.bill_logo_enabled and t.bill_logo]
    logo_printed: dict = {}
    if logo_ids:
        for tid, claimed in (
            PrintJob.objects.filter(
                tenant_id__in=logo_ids,
                kind=PrintJob.Kind.BILL,
                status=PrintJob.Status.PRINTED,
                payload__logo__url__isnull=False,
            )
            .exclude(claimed_by="")
            .values_list("tenant_id", "claimed_by")
            .distinct()
        ):
            logo_printed.setdefault(tid, set()).add(claimed)
    now = timezone.now()
    out: dict = {}
    for tenant in tenants:
        mine = agents.get(tenant.id, [])
        if not mine:
            out[tenant.id] = None
            continue
        extras = AgentExtras(
            tenant,
            mine,
            now=now,
            preloaded={
                "stations": stations.get(tenant.id, []),
                "drawer_branches": drawers.get(tenant.id, set()),
                "agent_count": len(mine),
                "logged": logged,
                "logo_printed": logo_printed.get(tenant.id, set()),
            },
        )
        out[tenant.id] = sum(
            1 for a in mine for step in extras.setup(a)["steps"] if step["state"] == "todo"
        )
    return out


def agent_rows(tenant: Tenant, agents: Iterable[PrintAgent]) -> list[dict[str, Any]]:
    """``PrintAgentSerializer`` rows + paper / capabilities / warning / self-check / setup."""
    from apps.printjobs.serializers import PrintAgentSerializer

    agents = list(agents)
    extras = AgentExtras(tenant, agents)
    data = PrintAgentSerializer(agents, many=True).data
    return [{**row, **extras.row(agent)} for agent, row in zip(agents, data)]


def heartbeat_extras(
    tenant: Tenant, agent: PrintAgent, *, stations: list | None = None
) -> dict[str, Any]:
    """The heartbeat's extra fields. With ``stations`` (the printer's effective stations,
    already loaded) it also gives ``prints``, sharing this one shop load (print-jobs.md
    § Lighter heartbeat)."""
    extras = AgentExtras(tenant, [agent])
    more: dict[str, Any] = {}
    if stations is not None:
        from apps.printjobs.services import agent_prints_labels

        extras._load()
        more["prints"] = agent_prints_labels(
            agent, stations=stations, drawer_branches=extras.drawer_branches
        )
    return {
        **more,
        "paper": paper_state(agent),
        "backup_route": backup_route_out(agent),
        "kot_buzzer": agent.kot_buzzer,
        "reprint_last_enabled": agent.reprint_last_enabled,
        "self_check_enabled": agent.self_check_enabled,
        "setup": extras.setup(agent),
    }


# --- backup printer ------------------------------------------------------------------

BACKUP_KINDS = (PrintJob.Kind.BILL, PrintJob.Kind.CREDIT_NOTE)
BACKUP_NOTE = "COPY – main printer failed"
ROUTE_BACKUP_SUFFIX = " (WiFi backup)"


def with_route_suffix(device_label: str, route: str | None) -> str:
    if route != "backup":
        return device_label
    base = device_label or ""
    if base.endswith(ROUTE_BACKUP_SUFFIX):
        return base[:128]
    return (base[: 128 - len(ROUTE_BACKUP_SUFFIX)] + ROUTE_BACKUP_SUFFIX)


def _main_printer(tenant: Tenant, job: PrintJob) -> PrintAgent | None:
    """The printer the job was for: its claimer, else the one whose stations take it."""
    from apps.printjobs.services import effective_stations

    agents = PrintAgent.objects.for_tenant(tenant).prefetch_related("stations")
    if job.claimed_by:
        return agents.filter(agent_id=job.claimed_by).first()
    catch_all = None
    for agent in agents.filter(backup_printer__isnull=False, prints_nothing=False):
        stations = effective_stations(agent)
        if not stations:
            catch_all = catch_all or agent
        elif job.station_id is not None and any(s.id == job.station_id for s in stations):
            return agent
    return catch_all


def queue_backup_copy(*, tenant: Tenant, job: PrintJob) -> PrintJob | None:
    """One copy of a failed bill / credit note on the main printer's backup printer, when
    that printer's app is online. Never for a copy, never twice. Audited ``print.job.backup``."""
    from apps.audit.services import record_audit
    from apps.printjobs.services import agent_is_online

    if job.kind not in BACKUP_KINDS or job.backup_of_id is not None:
        return None
    if job.status != PrintJob.Status.FAILED:
        return None
    main = _main_printer(tenant, job)
    if main is None or not main.backup_printer_id:
        return None
    backup = (
        PrintAgent.objects.for_tenant(tenant)
        .filter(pk=main.backup_printer_id)
        .exclude(pk=main.pk)
        .first()
    )
    if backup is None or not agent_is_online(backup):
        return None
    with transaction.atomic():
        PrintJob.objects.for_tenant(tenant).select_for_update().filter(pk=job.pk).first()
        if PrintJob.objects.for_tenant(tenant).filter(backup_of=job).exists():
            return None
        payload = dict(job.payload or {})
        payload["backup_note"] = BACKUP_NOTE
        copy = PrintJob.objects.create(
            tenant=tenant,
            kind=job.kind,
            status=PrintJob.Status.PENDING,
            payload=payload,
            invoice=job.invoice,
            order=job.order,
            station=None,
            backup_of=job,
            for_agent=backup.agent_id,
        )
        record_audit(
            action="print.job.backup",
            tenant=tenant,
            object_type="PrintJob",
            object_id=str(copy.pk),
            payload={
                "job_id": str(job.pk),
                "from_agent": main.agent_id,
                "to_agent": backup.agent_id,
            },
        )
    return copy


def backup_job_refs(tenant_id, jobs: Iterable[PrintJob]) -> dict:
    """``{original_id: {id, status, agent_name}}`` for jobs that have a backup copy —
    two queries for any number of jobs."""
    ids = [j.id for j in jobs if j.kind in BACKUP_KINDS and j.backup_of_id is None]
    if not ids:
        return {}
    copies = list(
        PrintJob.objects.filter(tenant_id=tenant_id, backup_of_id__in=ids)
        .order_by("backup_of_id", "-created_at")
        .only("id", "status", "for_agent", "backup_of_id", "created_at")
    )
    if not copies:
        return {}
    names = {
        a: (label or a)
        for a, label in PrintAgent.objects.filter(
            tenant_id=tenant_id, agent_id__in={c.for_agent for c in copies}
        ).values_list("agent_id", "device_label")
    }
    out: dict = {}
    for c in copies:
        out.setdefault(
            c.backup_of_id,
            {"id": str(c.id), "status": c.status, "agent_name": names.get(c.for_agent, c.for_agent)},
        )
    return out


# --- paper use report ----------------------------------------------------------------

PAPER_USE_DAYS_DEFAULT = 7
PAPER_USE_DAYS_MAX = 31


def paper_use(tenant: Tenant, *, days: int = PAPER_USE_DAYS_DEFAULT) -> list[dict[str, Any]]:
    """``[{agent_id, name, days: [{date, slips, bills, metres}], rolls_used}]`` over the
    last ``days`` shop-local days (today included), from printed jobs' ``paper_used_mm``."""
    try:
        tz = ZoneInfo(tenant.timezone or "Asia/Kolkata")
    except Exception:
        tz = ZoneInfo("Asia/Kolkata")
    from django.db.models import DateTimeField, ExpressionWrapper, F

    from apps.core.business_day import business_today, day_end_hour, day_start

    # Business days (business-day.md): a 00:30 slip counts for the night before.
    today = business_today(tenant)
    first = today - timedelta(days=days - 1)
    start = day_start(tenant, first)
    shifted = ExpressionWrapper(
        F("printed_at") - timedelta(hours=day_end_hour(tenant)), output_field=DateTimeField()
    )
    agents = list(PrintAgent.objects.for_tenant(tenant).order_by("agent_id"))
    rows = (
        PrintJob.objects.for_tenant(tenant)
        .filter(
            status=PrintJob.Status.PRINTED,
            printed_at__gte=start,
            claimed_by__in=[a.agent_id for a in agents],
        )
        .annotate(day=TruncDate(shifted, tzinfo=tz))
        .values("claimed_by", "day")
        .annotate(
            slips=Count("id"),
            bills=Count("id", filter=Q(kind=PrintJob.Kind.BILL)),
            mm=Sum("paper_used_mm"),
        )
        .order_by()
    )
    by_agent: dict[str, dict] = {}
    for r in rows:
        by_agent.setdefault(r["claimed_by"], {})[r["day"]] = r
    out = []
    for agent in agents:
        mine = by_agent.get(agent.agent_id, {})
        day_rows = []
        total_mm = 0
        for i in range(days):
            d = first + timedelta(days=i)
            r = mine.get(d)
            mm = int((r or {}).get("mm") or 0)
            total_mm += mm
            day_rows.append(
                {
                    "date": d.isoformat(),
                    "slips": (r or {}).get("slips", 0),
                    "bills": (r or {}).get("bills", 0),
                    "metres": round(mm / 1000, 2),
                }
            )
        roll_mm = effective_roll_m(agent) * 1000
        out.append(
            {
                "agent_id": agent.agent_id,
                "name": agent.device_label or agent.agent_id,
                "days": day_rows,
                "rolls_used": round(total_mm / roll_mm, 2) if roll_mm else 0,
            }
        )
    return out


def clean_days(raw) -> int:
    if raw in (None, ""):
        return PAPER_USE_DAYS_DEFAULT
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"days must be a whole number 1-{PAPER_USE_DAYS_MAX}.") from exc
    if not 1 <= value <= PAPER_USE_DAYS_MAX:
        raise ValueError(f"days must be a whole number 1-{PAPER_USE_DAYS_MAX}.")
    return value


# --- shop logo -----------------------------------------------------------------------

BILL_LOGO_MAX_BYTES = 300 * 1024


def bill_logo_payload(tenant: Tenant) -> dict | None:
    """BILL payload ``logo``: ``{url, width_px}`` (url relative; the poll answer makes it
    absolute) or null when off / no logo."""
    if not getattr(tenant, "bill_logo_enabled", False) or not getattr(tenant, "bill_logo", None):
        return None
    try:
        url = tenant.bill_logo.url
    except ValueError:
        return None
    return {"url": url, "width_px": tenant.bill_logo_width_px}


def bill_logo_settings(tenant: Tenant, request=None) -> dict:
    url = None
    if tenant.bill_logo:
        url = tenant.bill_logo.url
        if request is not None:
            url = request.build_absolute_uri(url)
    return {
        "bill_logo_url": url,
        "bill_logo_enabled": bool(tenant.bill_logo_enabled),
        "width_px": tenant.bill_logo_width_px if tenant.bill_logo else None,
    }
